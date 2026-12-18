"""Orchestrateur agentique déterministe, sans couplage au LLM.

Le fournisseur de décision est injecté : aucun appel Gemma/llama.cpp n'est fait
ici. L'orchestrateur valide la décision, exécute au plus deux outils du registre,
arrête la chaîne sur erreur et retourne un résultat structuré pour le chatbot.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.schemas.agent_security import AgentPrincipal
from app.schemas.tool_calling import (
    AgentDecision,
    AgentRunResult,
    AgentRunStatus,
    ToolExecutionContext,
    ToolResult,
    ToolStatus,
)
from app.services.agent_idempotency import (
    IDEMPOTENCY_DUPLICATE_REASON,
    IDEMPOTENCY_TOOL_NAME,
    AgentIdempotencyGuard,
    IdempotencyCheck,
    agent_idempotency_guard,
)
from app.services.agent_permission_policy import (
    DENIED_ERROR_CODE,
    DENIED_MESSAGE,
    AgentPermissionPolicy,
    agent_permission_policy,
)
from app.services.agent_policy import human_approval_reason
from app.services.tool_prompt_builder import MAX_TOOL_CALLS, ToolPromptBuilder, tool_prompt_builder
from app.services.tool_registry import ToolRegistry, tool_registry
from app.services.tool_result_formatter import ToolResultFormatter, tool_result_formatter

DecisionProvider = Callable[[str], Any]

_MAX_QUESTION_CHARS = 600


class AgentOrchestrator:
    """Coordonne décision -> validation -> exécution -> arrêt contrôlé."""

    def __init__(
        self,
        registry: ToolRegistry | None = None,
        prompt_builder: ToolPromptBuilder | None = None,
        formatter: ToolResultFormatter | None = None,
        permission_policy: AgentPermissionPolicy | None = None,
        idempotency_guard: AgentIdempotencyGuard | None = None,
    ) -> None:
        self.registry = registry or tool_registry
        self.prompt_builder = prompt_builder or tool_prompt_builder
        self.formatter = formatter or tool_result_formatter
        self.permission_policy = permission_policy or agent_permission_policy
        self.idempotency_guard = idempotency_guard or agent_idempotency_guard

    def run(
        self,
        question: str,
        *,
        decision_provider: DecisionProvider,
        db: Session,
        context: str | None = None,
        principal: AgentPrincipal | None = None,
        require_principal: bool = False,
        idempotency_key: str | None = None,
    ) -> AgentRunResult:
        """Exécute une question avec au maximum deux appels d'outils.

        ``principal`` est fourni uniquement par le backend. La décision du
        modèle ne peut ni le modifier ni en créer un autre : les champs
        supplémentaires sont refusés par ``AgentDecision`` (extra="forbid").

        Sur le chemin protégé (``require_principal=True``), un principal
        invalide refuse immédiatement, avant tout appel LLM et avant tout
        handler d'outil. ``idempotency_key`` est fourni par le backend, jamais
        par le modèle : il ne crée ni identité ni autorisation.
        """
        timings = {"decision_seconds": 0.0, "tools_seconds": 0.0}

        def _finish(**kwargs: Any) -> AgentRunResult:
            return self._result(**kwargs, timings=timings)

        clean_question = self._clean_question(question)

        def _permission_denied(
            reason_code: str,
            prior_results: list[ToolResult] | None = None,
        ) -> AgentRunResult:
            """Retourne un refus sûr, sans jamais exposer l'outil proposé."""
            prior = list(prior_results or [])
            refusal = self.permission_policy.denied_result(len(prior), reason_code)
            return _finish(
                status=AgentRunStatus.STOPPED,
                question=clean_question,
                results=[*prior, refusal],
                error_code=reason_code,
                message=DENIED_MESSAGE,
            )

        def _idempotency_denied(
            check: IdempotencyCheck,
            prior_results: list[ToolResult] | None = None,
        ) -> AgentRunResult:
            """Retourne un doublon structuré, sans donnée ni nom d'outil proposé."""
            prior = list(prior_results or [])
            refusal = ToolResult(
                step=len(prior),
                tool=IDEMPOTENCY_TOOL_NAME,
                status=ToolStatus.IDEMPOTENCY_DUPLICATE,
                data={},
                message="Cette opération a déjà été traitée.",
                error_code=check.reason_code or IDEMPOTENCY_DUPLICATE_REASON,
            )
            return _finish(
                status=AgentRunStatus.STOPPED,
                question=clean_question,
                results=[*prior, refusal],
                error_code=check.reason_code or IDEMPOTENCY_DUPLICATE_REASON,
                message="Cette opération a déjà été traitée.",
            )

        # Chemin protégé : le principal est vérifié avant toute décision LLM
        # et avant tout appel au registre, donc avant tout handler d'outil.
        if require_principal:
            principal_reason = self.permission_policy.check_principal(principal)
            if principal_reason is not None:
                return _permission_denied(principal_reason)

        if not clean_question:
            return _finish(
                status=AgentRunStatus.CLARIFICATION_REQUIRED,
                question="",
                needs_clarification=True,
                clarification_message="Votre question est vide. Pouvez-vous préciser votre demande ?",
            )

        # Règle déterministe : certaines demandes sont bloquées avant même
        # toute génération. Le modèle ne peut pas lever ce blocage.
        policy_reason = human_approval_reason(clean_question)
        if policy_reason is not None:
            return _finish(
                status=AgentRunStatus.HUMAN_APPROVAL_REQUIRED,
                question=clean_question,
                error_code="HUMAN_APPROVAL_REQUIRED",
                message=policy_reason,
            )

        results: list[ToolResult] = []
        executed_signatures: set[tuple[str, str]] = set()
        final_answer_hint: str | None = None
        limit_reached = False

        for _ in range(MAX_TOOL_CALLS):
            prompt = self.prompt_builder.build_decision_prompt(
                clean_question,
                context=context,
                previous_results=results,
            )

            decision_started = time.perf_counter()
            try:
                decision = self._coerce_decision(decision_provider(prompt))
            except Exception:
                timings["decision_seconds"] += time.perf_counter() - decision_started
                return _finish(
                    status=AgentRunStatus.CLARIFICATION_REQUIRED,
                    question=clean_question,
                    results=results,
                    final_answer_hint=final_answer_hint,
                    needs_clarification=True,
                    clarification_message="Je n'ai pas compris la demande. Pouvez-vous la reformuler ?",
                    error_code="AGENT_DECISION_INVALID",
                )
            timings["decision_seconds"] += time.perf_counter() - decision_started

            if decision.requires_human_approval:
                return _finish(
                    status=AgentRunStatus.HUMAN_APPROVAL_REQUIRED,
                    question=clean_question,
                    results=results,
                    final_answer_hint=final_answer_hint,
                    message=decision.human_approval_reason
                    or "Cette demande nécessite une validation humaine avant toute action.",
                    error_code="HUMAN_APPROVAL_REQUIRED",
                )

            if decision.needs_clarification:
                return _finish(
                    status=AgentRunStatus.CLARIFICATION_REQUIRED,
                    question=clean_question,
                    results=results,
                    final_answer_hint=final_answer_hint,
                    needs_clarification=True,
                    clarification_message=decision.clarification_reason
                    or "Pouvez-vous préciser votre demande ?",
                )

            if decision.final_answer_hint:
                final_answer_hint = decision.final_answer_hint

            calls = decision.tool_calls
            if not calls:
                return _finish(
                    status=AgentRunStatus.COMPLETED,
                    question=clean_question,
                    results=results,
                    final_answer_hint=final_answer_hint,
                    message="Aucun outil supplémentaire n'est nécessaire.",
                )

            remaining = MAX_TOOL_CALLS - len(results)
            if len(calls) > remaining:
                # La décision peut en demander plus : l'orchestrateur coupe ici.
                limit_reached = True
                calls = calls[:remaining]

            for call in calls:
                signature = (call.name, json.dumps(call.arguments, sort_keys=True, default=str))
                if signature in executed_signatures:
                    # Le modèle propose deux fois le même appel : le backend
                    # évite une exécution redondante et conclut avec les données
                    # déjà obtenues.
                    return _finish(
                        status=AgentRunStatus.COMPLETED,
                        question=clean_question,
                        results=results,
                        final_answer_hint=final_answer_hint,
                        message="Les données de cet appel sont déjà disponibles.",
                    )
                executed_signatures.add(signature)
                tool_started = time.perf_counter()
                tool_context = ToolExecutionContext(
                    db=db,
                    previous_results=results,
                    principal=principal,
                )
                # Autorisation backend, avant tout appel au registre : le nom
                # proposé par le modèle n'est jamais une autorisation.
                permission = self.permission_policy.authorize(
                    call.name,
                    tool_context,
                    require_principal=require_principal,
                )
                if not permission.allowed:
                    timings["tools_seconds"] += time.perf_counter() - tool_started
                    return _permission_denied(
                        permission.reason_code or DENIED_ERROR_CODE,
                        results,
                    )

                # Idempotence après la permission et avant tout handler : une
                # opération refusée ne réserve même pas de clé. Les lectures
                # ne sont pas gérées par la garde (NOT_APPLICABLE).
                idem = self.idempotency_guard.acquire(
                    call.name,
                    principal,
                    call.arguments,
                    idempotency_key,
                )
                if not idem.can_execute:
                    timings["tools_seconds"] += time.perf_counter() - tool_started
                    return _idempotency_denied(idem, results)

                claim = idem.claim
                try:
                    result = self.registry.execute(call.name, call.arguments, tool_context)
                except BaseException:
                    if claim is not None:
                        self.idempotency_guard.release(claim)
                    raise
                if claim is not None:
                    self.idempotency_guard.complete(claim, result)
                timings["tools_seconds"] += time.perf_counter() - tool_started
                results.append(result)

                # Le nom d'un outil refusé n'est pas utile au chatbot et ne doit
                # pas etre renvoye tel quel dans la reponse structurée.
                if result.status in (ToolStatus.UNKNOWN_TOOL, ToolStatus.FORBIDDEN_TOOL):
                    result.tool = "outil_refuse"

                stop = self._stop_from_result(result)
                if stop is not None:
                    status, needs_clarification, clarification_message, error_code, message = stop
                    return _finish(
                        status=status,
                        question=clean_question,
                        results=results,
                        final_answer_hint=final_answer_hint,
                        needs_clarification=needs_clarification,
                        clarification_message=clarification_message,
                        error_code=error_code,
                        message=message,
                    )

                if len(results) >= MAX_TOOL_CALLS:
                    break

            if limit_reached or len(results) >= MAX_TOOL_CALLS:
                reached = limit_reached
                return _finish(
                    status=AgentRunStatus.STOPPED if reached else AgentRunStatus.COMPLETED,
                    question=clean_question,
                    results=results,
                    final_answer_hint=final_answer_hint,
                    error_code="AGENT_TOOL_LIMIT_REACHED" if reached else None,
                    message=(
                        "Limite de deux outils atteinte pour cette question."
                        if reached
                        else "Les outils nécessaires ont été exécutés."
                    ),
                )

        return _finish(
            status=AgentRunStatus.COMPLETED,
            question=clean_question,
            results=results,
            final_answer_hint=final_answer_hint,
            message="Exécution terminée.",
        )

    @staticmethod
    def _coerce_decision(raw: Any) -> AgentDecision:
        """Accepte un objet AgentDecision, un dict ou du JSONBrut, rien d'autre."""
        if isinstance(raw, AgentDecision):
            return raw

        if isinstance(raw, str):
            text = raw.strip()
            if text.startswith("```"):
                text = re.sub(r"^```(?:json)?\s*", "", text)
                text = re.sub(r"\s*```$", "", text)
            raw = json.loads(text)

        if isinstance(raw, dict):
            return AgentDecision.model_validate(raw)

        raise ValueError("Decision non exploitable.")

    @staticmethod
    def _clean_question(question: Any) -> str:
        if not isinstance(question, str):
            return ""
        return question.strip()[:_MAX_QUESTION_CHARS]

    @staticmethod
    def _stop_from_result(
        result: ToolResult,
    ) -> tuple[AgentRunStatus, bool, str | None, str | None, str | None] | None:
        """Traduit un statut d'outil en arrêt contrôlé, sans détail technique."""
        if result.status is ToolStatus.SUCCESS:
            return None
        if result.status is ToolStatus.NO_DATA:
            return (
                AgentRunStatus.STOPPED,
                False,
                None,
                "NO_DATA",
                "Aucune donnée disponible pour cette demande.",
            )
        if result.status is ToolStatus.INVALID_ARGUMENTS:
            return (
                AgentRunStatus.CLARIFICATION_REQUIRED,
                True,
                "Les informations fournies ne permettent pas d'identifier les données demandées.",
                result.error_code or "TOOL_ARGUMENTS_INVALID",
                None,
            )
        if result.status is ToolStatus.EXECUTION_ERROR:
            return (
                AgentRunStatus.STOPPED,
                False,
                None,
                "TOOL_EXECUTION_ERROR",
                "L'outil n'a pas pu être exécuté.",
            )
        if result.status is ToolStatus.UNKNOWN_TOOL:
            return (
                AgentRunStatus.STOPPED,
                False,
                None,
                "UNKNOWN_TOOL",
                "Cet outil n'est pas disponible.",
            )
        if result.status is ToolStatus.FORBIDDEN_TOOL:
            return (
                AgentRunStatus.STOPPED,
                False,
                None,
                "FORBIDDEN_TOOL",
                "Cet outil n'est pas autorisé.",
            )
        if result.status is ToolStatus.IDEMPOTENCY_DUPLICATE:
            return (
                AgentRunStatus.STOPPED,
                False,
                None,
                result.error_code or "IDEMPOTENCY_DUPLICATE",
                "Cette opération a déjà été traitée.",
            )
        if result.status is ToolStatus.HUMAN_APPROVAL_REQUIRED:
            return (
                AgentRunStatus.HUMAN_APPROVAL_REQUIRED,
                False,
                None,
                "HUMAN_APPROVAL_REQUIRED",
                "Une validation humaine est requise avant toute action.",
            )
        return (
            AgentRunStatus.STOPPED,
            False,
            None,
            "TOOL_RESULT_UNHANDLED",
            "L'exécution a été arrêtée.",
        )

    def _result(
        self,
        *,
        status: AgentRunStatus,
        question: str,
        results: list[ToolResult] | None = None,
        final_answer_hint: str | None = None,
        needs_clarification: bool = False,
        clarification_message: str | None = None,
        error_code: str | None = None,
        message: str | None = None,
        timings: dict[str, float] | None = None,
    ) -> AgentRunResult:
        tool_results = results or []
        return AgentRunResult(
            status=status,
            question=question,
            calls_used=len(tool_results),
            tool_results=list(tool_results),
            data=self.formatter.format_for_chatbot(tool_results),
            final_answer_hint=final_answer_hint,
            needs_clarification=needs_clarification,
            clarification_message=clarification_message,
            error_code=error_code,
            message=message,
            timings=timings or {"decision_seconds": 0.0, "tools_seconds": 0.0},
        )


agent_orchestrator = AgentOrchestrator()
