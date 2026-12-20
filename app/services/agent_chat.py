"""Pont entre le chatbot existant et l'orchestrateur agentique.

Ce module n'exécute aucun outil directement : il délègue à l'orchestrateur,
transmet uniquement les résultats SUCCESS à la génération finale et conserve
RAG, contexte officiel et grounding. Aucune décision du modèle n'est présentée
comme une décision officielle de l'administration.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from app.core.errors import APIError
from app.schemas.agent_security import AgentPrincipal
from app.schemas.tool_calling import AgentRunResult, AgentRunStatus, ToolResult, ToolStatus
from app.services import llm_provider, prompt_builder
from app.services.agent_idempotency import IDEMPOTENCY_KEY_INVALID_REASON
from app.services.agent_permission_policy import PERMISSION_REASON_CODES
from app.services.agent_orchestrator import agent_orchestrator
from app.services.agent_router import AgentRoute, route_question
from app.services.grounded_answer_validator import grounded_answer_validator
from app.services.tool_result_formatter import tool_result_formatter

logger = logging.getLogger(__name__)

HUMAN_APPROVAL_REPLY = (
    "Cette demande nécessite une validation humaine : je ne peux ni prendre de décision "
    "d'admission ou d'inscription, ni effectuer un paiement ou publier une donnée. "
    "Un responsable de l'établissement doit traiter votre demande. "
    "Pour une question d'information (conditions d'admission, frais, modalités de paiement), "
    "reformulez sans demander de décision."
)

CLARIFICATION_REPLY = (
    "Pouvez-vous préciser votre demande ? Par exemple : formations IIT ou ISB, "
    "conditions d'admission, frais de scolarité ou modalités de paiement."
)

NO_DATA_REPLY = (
    "Je ne trouve aucune donnée officielle disponible pour cette demande. "
    "Contactez l'établissement pour confirmation."
)

EXECUTION_ERROR_REPLY = (
    "La consultation des données officielles n'a pas pu aboutir. "
    "Aucune information n'est inventée : contactez l'établissement pour confirmer."
)

DUPLICATE_REPLY = (
    "Cette opération a déjà été prise en compte. "
    "Aucune nouvelle action n'a été effectuée. "
    "Contactez l'établissement si vous pensez qu'il s'agit d'une erreur."
)

FORBIDDEN_REPLY = (
    "Cette opération n'est pas autorisée via l'assistant. "
    "Une validation humaine est requise auprès de l'établissement."
)

ExistingReply = Callable[[], tuple[str, list[dict], bool]]


def human_approval_reply() -> tuple[str, list[dict], bool]:
    """Réponse fixe, sans modèle et sans outil, pour une opération sensible."""
    return HUMAN_APPROVAL_REPLY, [], True


def clarification_reply() -> tuple[str, list[dict], bool]:
    """Réponse fixe pour une question trop vague, sans modèle et sans outil."""
    return CLARIFICATION_REPLY, [], True


def route(question: str) -> AgentRoute:
    """Expose le routage déterministe au chatbot."""
    return route_question(question)


def run_agent_reply(
    *,
    question: str,
    chunks: list[dict],
    recent_history: list[dict[str, str]],
    official_context: str | None,
    language: str | None,
    db: Any,
    existing_reply_fn: ExistingReply,
    principal: AgentPrincipal | None = None,
    require_principal: bool = False,
    idempotency_key: str | None = None,
) -> tuple[str, list[dict], bool]:
    """Exécute l'agent puis génère une réponse à partir des seules données autorisées.

    Le principal vient de la route authentifiée ; il n'est jamais lu dans la
    question, dans la décision JSON ni dans les arguments d'outil.
    """
    provider_state: dict[str, Any] = {"error": None, "successful": False}

    def decision_provider(prompt: str) -> Any:
        try:
            decision = llm_provider.generate_agent_decision(prompt)
            provider_state["successful"] = True
            return decision
        except APIError as exc:
            provider_state["error"] = exc
            raise

    run_started = time.perf_counter()
    run = agent_orchestrator.run(
        question,
        decision_provider=decision_provider,
        db=db,
        principal=principal,
        require_principal=require_principal,
        idempotency_key=idempotency_key,
    )
    run_seconds = time.perf_counter() - run_started
    timings = dict(run.timings)
    logger.info(
        "agent_run status=%s calls=%s decision=%.3fs tools=%.3fs total=%.3fs",
        run.status.value,
        run.calls_used,
        timings.get("decision_seconds", 0.0),
        timings.get("tools_seconds", 0.0),
        run_seconds,
    )

    provider_error: APIError | None = provider_state["error"]
    if provider_error is not None and provider_error.status_code >= 503:
        # Serveur indisponible : un fallback vers le même serveur serait un
        # appel LLM inutile. L'erreur est explicite, jamais silencieuse.
        logger.warning("agent_llm_unavailable code=%s", provider_error.error_code)
        raise provider_error

    if run.status is AgentRunStatus.HUMAN_APPROVAL_REQUIRED:
        logger.info("agent_human_approval code=%s", run.error_code or "HUMAN_APPROVAL_REQUIRED")
        return HUMAN_APPROVAL_REPLY, chunks, True

    if run.status is AgentRunStatus.CLARIFICATION_REQUIRED:
        # Une décision invalide ne déclenche pas un second appel LLM : on
        # répond par une clarification déterministe et on journalise le code.
        message = run.clarification_message or CLARIFICATION_REPLY
        logger.info("agent_clarification code=%s", run.error_code or "AGENT_DECISION_INVALID")
        return message, chunks, True

    if run.status is AgentRunStatus.STOPPED:
        reply = _stopped_reply(run)
        logger.info("agent_stopped code=%s", run.error_code or "UNKNOWN")
        return reply, chunks, True

    authorized = [item for item in run.tool_results if item.status is ToolStatus.SUCCESS]
    if not authorized:
        if run.status is AgentRunStatus.COMPLETED:
            # L'agent a répondu sans proposer d'outil : repli sûr vers le
            # pipeline existant, toujours fondé sur le contexte officiel/RAG.
            logger.warning("agent_fallback_existing reason=NO_TOOL_CALL")
            return existing_reply_fn()
        logger.info("agent_no_authorized_data status=%s", run.status.value)
        return NO_DATA_REPLY, chunks, True

    tool_context, annotated = tool_result_formatter.prepare_final_answer(authorized)
    if not tool_context:
        return NO_DATA_REPLY, chunks, True

    generation_started = time.perf_counter()
    try:
        messages = prompt_builder.build_messages(
            question,
            chunks,
            recent_history,
            official_context=official_context or "",
            tool_context=tool_context,
        )
        raw_reply = llm_provider.generate(messages, question, recent_history, language)
        validation = grounded_answer_validator.validate(
            raw_reply,
            authorized=annotated,
            chunks=chunks,
            official_context=official_context or "",
        )
        if validation.accepted:
            reply = raw_reply.strip()
            note = tool_result_formatter.human_status_note(annotated)
            if note and note not in reply:
                reply += "\n" + note
        else:
            reply = _authorized_data_reply(annotated)
            logger.warning("agent_final_answer_rejected reason=%s", validation.reason)
    except APIError as exc:
        # Repli déterministe : on restitue uniquement les données autorisées,
        # sans appeler à nouveau le modèle indisponible.
        logger.warning("agent_final_generation_failed code=%s", exc.error_code)
        reply = _authorized_data_reply(annotated)
    generation_seconds = time.perf_counter() - generation_started

    logger.info(
        "agent_final_generation_seconds=%.3f authorized_tools=%s",
        generation_seconds,
        ",".join(item.tool for item in authorized),
    )
    return reply, chunks, False


def _grounded_final_reply(
    reply: str,
    authorized: list[ToolResult],
    chunks: list[dict] | None = None,
    official_context: str | None = None,
) -> str:
    """Rejette une réponse finale non ancrée, avec repli sur les faits autorisés.

    Conservée comme point d'entrée unique pour le contrôle final : la logique
    déterministe est maintenant centralisée dans ``grounded_answer_validator``
    afin de vérifier chaque affirmation, et pas seulement une valeur correcte.
    """
    _, annotated = tool_result_formatter.prepare_final_answer(authorized)
    validation = grounded_answer_validator.validate(
        reply,
        authorized=annotated,
        chunks=chunks,
        official_context=official_context or "",
    )
    if validation.accepted:
        return (reply or "").strip()
    return _authorized_data_reply(annotated)


def _readable_values(data: Any) -> list[str]:
    """Valeurs humaines extraites des données SUCCESS, hors identifiants."""
    values: list[str] = []
    if isinstance(data, dict):
        for key, value in data.items():
            if str(key).endswith("_id") or str(key) == "id":
                continue
            values.extend(_readable_values(value))
    elif isinstance(data, list):
        for item in data:
            values.extend(_readable_values(item))
    elif isinstance(data, str):
        text = data.strip()
        # L'institution seule est trop générique : elle apparaît dans la
        # question même quand le modèle n'utilise aucune donnée d'outil.
        if text.casefold() not in {"iit", "isb"} and (len(text) >= 5 or text.isdigit()):
            values.append(text)
    elif isinstance(data, float) and data.is_integer():
        values.append(str(int(data)))
    return values


def _stopped_reply(run: AgentRunResult) -> str:
    """Réponse fixe et sûre pour un arrêt contrôlé de l'orchestrateur."""
    if run.error_code == "NO_DATA":
        return NO_DATA_REPLY
    if any(
        item.status is ToolStatus.IDEMPOTENCY_DUPLICATE for item in run.tool_results
    ) or run.error_code in {"DUPLICATE_COMPLETED", "DUPLICATE_IN_PROGRESS"}:
        return DUPLICATE_REPLY
    if run.error_code in {"FORBIDDEN_TOOL", "UNKNOWN_TOOL"} or (
        run.error_code in PERMISSION_REASON_CODES
    ) or run.error_code == IDEMPOTENCY_KEY_INVALID_REASON:
        return FORBIDDEN_REPLY
    return EXECUTION_ERROR_REPLY


def _authorized_data_reply(authorized: list[ToolResult]) -> str:
    """Restitue les faits autorisés sans génération et sans ajout d'information."""
    body = tool_result_formatter.format_for_human(authorized)
    return (
        "Voici les données officielles disponibles pour votre question :\n"
        + (body or "Aucune donnée détaillée.")
        + "\nContactez l'établissement pour confirmation."
    )


__all__ = [
    "AgentRoute",
    "AgentRunResult",
    "ToolResult",
    "DUPLICATE_REPLY",
    "clarification_reply",
    "human_approval_reply",
    "route",
    "run_agent_reply",
]
