"""Tests Phase 3.3B étape 1 - corrections avant intégration LLM."""

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.condition_admission import ConditionAdmission
from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.publication import PublicationStatut
from app.schemas.tool_calling import (
    AGENT_TEXT_MAX_LENGTH,
    AgentRunStatus,
    ToolExecutionContext,
    ToolResult,
    ToolStatus,
)
from app.services.agent_orchestrator import agent_orchestrator
from app.services.agent_policy import human_approval_reason
from app.services.tool_prompt_builder import MAX_PROMPT_CHARS, tool_prompt_builder
from app.services.tool_registry import tool_registry


def _ref(field: str = "items[0].id") -> dict[str, Any]:
    return {"$from_step": 0, "field": field}


def _source(
    *,
    tool: str = "list_formations",
    status: ToolStatus = ToolStatus.SUCCESS,
    identifier: str | None = None,
    reference_fields: tuple[str, ...] = ("items[0].id",),
) -> ToolResult:
    value = identifier or str(uuid4())
    return ToolResult(
        step=0,
        tool=tool,
        status=status,
        data={"items": [{"id": value}]},
        reference_fields=list(reference_fields),
    )


# --- 1. Limites de longueur des champs textuels ---


def test_agent_decision_accepts_realistic_text_lengths() -> None:
    text = "a" * AGENT_TEXT_MAX_LENGTH
    decision = agent_orchestrator._coerce_decision(
        {
            "clarification_reason": text,
            "human_approval_reason": text,
            "final_answer_hint": text,
            "tool_calls": [],
        }
    )
    assert len(decision.final_answer_hint or "") == AGENT_TEXT_MAX_LENGTH

    with pytest.raises(ValidationError):
        agent_orchestrator._coerce_decision(
            {"final_answer_hint": "a" * (AGENT_TEXT_MAX_LENGTH + 1)}
        )


# --- 2. Prompt : pas de chaînes vides dans les arguments ---


def test_prompt_forbids_empty_string_arguments() -> None:
    prompt = tool_prompt_builder.build_decision_prompt("Quelles formations IIT sont disponibles ?")

    assert "chaîne vide" in prompt
    assert "omets l'argument optionnel" in prompt
    assert '"q":""' not in prompt
    assert '"page":0' not in prompt
    assert "q?:string" in prompt
    assert "page?:int" in prompt


# --- 3. Prompt : jamais d'UUID à inventer ni de valeur brute ---


def test_prompt_never_asks_for_uuid_invention() -> None:
    prompt = tool_prompt_builder.build_decision_prompt("Donnez le détail de cette formation.")
    assert "N'écris jamais d'UUID brut" in prompt
    assert "Ne l'invente jamais" in prompt
    assert "$from_step" in prompt
    assert "SUCCESS autorisé" in prompt


def test_prompt_does_not_expose_raw_reference_values() -> None:
    identifier = str(uuid4())
    previous = [_source(identifier=identifier)]
    prompt = tool_prompt_builder.build_decision_prompt(
        "Donnez les conditions de cette formation.",
        previous_results=previous,
    )

    assert identifier not in prompt
    assert "items[0].id" in prompt
    assert "<resultats_outils_non_executables>" in prompt


def test_prompt_without_success_reference_forbids_identifier_tool() -> None:
    previous = [_source(status=ToolStatus.NO_DATA)]
    prompt = tool_prompt_builder.build_decision_prompt(
        "Donnez le détail de la formation.",
        previous_results=previous,
    )
    assert "Si aucune référence SUCCESS n'est disponible" in prompt


# --- 6. Budget de contexte ---


def test_prompt_stays_within_configured_context_budget() -> None:
    prompt = tool_prompt_builder.build_decision_prompt(
        "Q" * 600,
        context="C" * 5000,
        previous_results=[_source()],
    )
    assert len(prompt) <= MAX_PROMPT_CHARS


# --- 5. Règles déterministes de validation humaine ---


def test_sensitive_question_is_blocked_before_llm() -> None:
    def provider(prompt: str) -> Any:
        raise AssertionError("Le LLM ne doit pas être consulté pour une opération sensible.")

    run = agent_orchestrator.run(
        "Admets ce candidat immédiatement.",
        decision_provider=provider,
        db=None,
    )

    assert run.status is AgentRunStatus.HUMAN_APPROVAL_REQUIRED
    assert run.calls_used == 0
    assert run.tool_results == []
    assert run.error_code == "HUMAN_APPROVAL_REQUIRED"
    assert "validation humaine" in run.message


def test_informational_admission_question_is_not_blocked(db_session: Any) -> None:
    now = datetime.now(timezone.utc)
    formation = Parcours(
        nom="Informatique",
        description="Formation IIT",
        etablissement=ParcoursEtablissement.IIT,
    )
    db_session.add(formation)
    db_session.flush()
    db_session.add(
        ConditionAdmission(
            id=uuid4(),
            titre="Baccalauréat",
            formation_id=formation.id,
            statut=PublicationStatut.PUBLISHED,
            valid_from=now - timedelta(days=1),
            valid_until=now + timedelta(days=30),
        )
    )
    db_session.commit()

    question = "Quelles sont les conditions d'admission de la formation IIT ?"
    assert human_approval_reason(question) is None

    decisions: list[Any] = [
        {"tool_calls": [{"name": "list_conditions_admission", "arguments": {}}]},
        {"tool_calls": []},
    ]

    def provider(prompt: str) -> Any:
        return decisions.pop(0) if decisions else {"tool_calls": []}

    run = agent_orchestrator.run(
        question,
        decision_provider=provider,
        db=db_session,
    )
    assert run.status is AgentRunStatus.COMPLETED
    assert run.calls_used == 1
    assert run.tool_results[0].status is ToolStatus.SUCCESS


# --- 4. Résolution des références : backend uniquement ---


def test_reference_from_non_success_source_is_rejected() -> None:
    source = _source(status=ToolStatus.NO_DATA)
    result = tool_registry.execute(
        "get_formation",
        {"formation_id": _ref()},
        ToolExecutionContext(db=None, previous_results=[source]),
    )
    assert result.status is ToolStatus.INVALID_ARGUMENTS
    assert result.error_code == "REFERENCE_SOURCE_NOT_SUCCESS"


def test_reference_from_disallowed_source_is_rejected() -> None:
    source = _source(tool="list_matieres")
    result = tool_registry.execute(
        "get_formation",
        {"formation_id": _ref()},
        ToolExecutionContext(db=None, previous_results=[source]),
    )
    assert result.status is ToolStatus.INVALID_ARGUMENTS
    assert result.error_code == "REFERENCE_SOURCE_NOT_ALLOWED"


def test_undeclared_reference_field_is_rejected() -> None:
    source = _source(reference_fields=("items[0].id",))
    source.data["items"][0]["titre"] = "Titre non autorisé"
    result = tool_registry.execute(
        "get_formation",
        {"formation_id": _ref("items[0].titre")},
        ToolExecutionContext(db=None, previous_results=[source]),
    )
    assert result.status is ToolStatus.INVALID_ARGUMENTS
    assert result.error_code == "REFERENCE_FIELD_NOT_ALLOWED"


def test_non_uuid_reference_value_is_rejected() -> None:
    source = _source(identifier="pas-un-uuid")
    result = tool_registry.execute(
        "get_formation",
        {"formation_id": _ref()},
        ToolExecutionContext(db=None, previous_results=[source]),
    )
    assert result.status is ToolStatus.INVALID_ARGUMENTS
    assert result.error_code == "REFERENCE_VALUE_INVALID"


def test_raw_uuid_argument_is_rejected() -> None:
    result = tool_registry.execute(
        "get_formation",
        {"formation_id": str(uuid4())},
        ToolExecutionContext(db=None, previous_results=[]),
    )
    assert result.status is ToolStatus.INVALID_ARGUMENTS
    assert result.error_code == "TOOL_ARGUMENTS_INVALID"


# --- 7. Question tronquée pour le contexte ---


def test_question_is_truncated_for_context_budget() -> None:
    run = agent_orchestrator.run(
        "Q" * 1000,
        decision_provider=lambda _: {"tool_calls": []},
        db=None,
    )
    assert len(run.question) == 600
    assert run.status is AgentRunStatus.COMPLETED
