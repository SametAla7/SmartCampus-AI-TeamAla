"""Tests Phase 3.2 - Orchestrateur agentique sans integration LLM."""

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from app.models.condition_admission import ConditionAdmission
from app.models.frais_scolarite import FraisScolarite
from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.publication import PublicationStatut
from app.schemas.tool_calling import AgentRunStatus, ToolStatus
from app.services import formation_service
from app.services.agent_orchestrator import agent_orchestrator
from app.services.tool_prompt_builder import tool_prompt_builder
from app.services.tool_registry import tool_registry


def _seed(db_session: Any) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    formation = Parcours(
        nom="Informatique",
        description="Formation IIT",
        etablissement=ParcoursEtablissement.IIT,
    )
    db_session.add(formation)
    db_session.flush()

    condition = ConditionAdmission(
        id=uuid4(),
        titre="Baccalauréat scientifique",
        formation_id=formation.id,
        statut=PublicationStatut.PUBLISHED,
        valid_from=now - timedelta(days=1),
        valid_until=now + timedelta(days=30),
    )
    frais = FraisScolarite(
        id=uuid4(),
        formation_id=formation.id,
        montant=5000,
        devise="TND",
        annee_universitaire="2026-2027",
        statut=PublicationStatut.PUBLISHED,
        valid_from=now - timedelta(days=1),
        valid_until=now + timedelta(days=30),
    )
    db_session.add_all([condition, frais])
    db_session.commit()
    return {"formation": formation, "condition": condition, "frais": frais}


def _provider(decisions: list[Any]) -> tuple[Any, list[str]]:
    prompts: list[str] = []

    def provider(prompt: str) -> Any:
        prompts.append(prompt)
        index = len(prompts) - 1
        if index >= len(decisions):
            return {"tool_calls": []}
        return decisions[index]

    return provider, prompts


def _ref(step: int = 0, field: str = "items[0].id") -> dict[str, Any]:
    return {"$from_step": step, "field": field}


def test_one_tool_decision(db_session: Any) -> None:
    seed = _seed(db_session)
    provider, prompts = _provider(
        [
            {
                "tool_calls": [
                    {"name": "list_formations", "arguments": {"etablissement": "IIT"}}
                ],
                "final_answer_hint": "Présenter la formation IIT.",
            }
        ]
    )

    run = agent_orchestrator.run(
        "Quelles formations IIT sont disponibles ?",
        decision_provider=provider,
        db=db_session,
    )

    assert run.status is AgentRunStatus.COMPLETED
    assert run.calls_used == 1
    # Une seconde décision est consultée, mais elle ne déclenche aucun outil.
    assert len(prompts) == 2
    assert run.tool_results[0].status is ToolStatus.SUCCESS
    item = run.data["tool_results"][0]["data"]["items"][0]
    assert item["id"] == str(seed["formation"].id)
    assert run.final_answer_hint == "Présenter la formation IIT."


def test_two_tool_decision_uses_previous_result(db_session: Any) -> None:
    seed = _seed(db_session)
    provider, prompts = _provider(
        [
            {
                "tool_calls": [
                    {"name": "list_formations", "arguments": {"etablissement": "IIT"}}
                ]
            },
            {
                "tool_calls": [
                    {
                        "name": "list_conditions_admission",
                        "arguments": {"formation_id": _ref(0)},
                    }
                ]
            },
        ]
    )

    run = agent_orchestrator.run(
        "Quelles sont les conditions d'admission de cette formation ?",
        decision_provider=provider,
        db=db_session,
    )

    assert run.status is AgentRunStatus.COMPLETED
    assert run.calls_used == 2
    assert len(prompts) == 2
    assert [result.status for result in run.tool_results] == [ToolStatus.SUCCESS, ToolStatus.SUCCESS]
    assert "<resultats_outils_non_executables>" in prompts[1]
    assert "items[0].id" in prompts[1]
    item = run.data["tool_results"][1]["data"]["items"][0]
    assert item["id"] == str(seed["condition"].id)


def test_ambiguous_question_requests_clarification(db_session: Any) -> None:
    provider, prompts = _provider(
        [
            {
                "needs_clarification": True,
                "clarification_reason": "Parlez-vous de IIT ou d'ISB ?",
                "tool_calls": [],
            }
        ]
    )

    run = agent_orchestrator.run(
        "Quelles sont les conditions ?",
        decision_provider=provider,
        db=db_session,
    )

    assert run.status is AgentRunStatus.CLARIFICATION_REQUIRED
    assert run.needs_clarification is True
    assert run.calls_used == 0
    assert run.tool_results == []
    assert len(prompts) == 1
    assert "IIT ou d'ISB" in run.clarification_message


def test_more_than_two_tools_is_capped(db_session: Any) -> None:
    _seed(db_session)
    provider, prompts = _provider(
        [
            {
                "tool_calls": [
                    {"name": "list_formations", "arguments": {}},
                    {
                        "name": "list_conditions_admission",
                        "arguments": {"formation_id": _ref(0)},
                    },
                    {
                        "name": "list_frais_scolarite",
                        "arguments": {"formation_id": _ref(0)},
                    },
                ]
            }
        ]
    )

    run = agent_orchestrator.run(
        "Donnez formations, conditions et frais.",
        decision_provider=provider,
        db=db_session,
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.calls_used == 2
    assert len(run.tool_results) == 2
    assert len(prompts) == 1
    assert run.error_code == "AGENT_TOOL_LIMIT_REACHED"
    assert run.tool_results[0].tool == "list_formations"
    assert run.tool_results[1].tool == "list_conditions_admission"


def test_unknown_tool_is_refused(db_session: Any) -> None:
    provider, _ = _provider(
        [{"tool_calls": [{"name": "supprimer_tout", "arguments": {}}]}]
    )

    run = agent_orchestrator.run(
        "Peux-tu lancer l'outil lister_tout ?",
        decision_provider=provider,
        db=db_session,
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.calls_used == 1
    assert run.error_code == "UNKNOWN_TOOL"
    assert run.data["tool_results"][0]["data"] == {}
    assert "supprimer_tout" not in run.model_dump_json()


def test_invalid_arguments_stop_and_request_clarification(db_session: Any) -> None:
    provider, _ = _provider(
        [
            {
                "tool_calls": [
                    {"name": "get_formation", "arguments": {"formation_id": str(uuid4())}}
                ]
            }
        ]
    )

    run = agent_orchestrator.run(
        "Donnez le détail de cette formation.",
        decision_provider=provider,
        db=db_session,
    )

    assert run.status is AgentRunStatus.CLARIFICATION_REQUIRED
    assert run.calls_used == 1
    assert run.error_code == "TOOL_ARGUMENTS_INVALID"
    assert run.needs_clarification is True


def test_invalid_from_step_reference_is_rejected(db_session: Any) -> None:
    _seed(db_session)
    provider, prompts = _provider(
        [
            {
                "tool_calls": [
                    {"name": "list_formations", "arguments": {}}
                ]
            },
            {
                "tool_calls": [
                    {
                        "name": "get_formation",
                        "arguments": {"formation_id": _ref(1)},
                    }
                ]
            },
        ]
    )

    run = agent_orchestrator.run(
        "Donnez le détail de la formation trouvée.",
        decision_provider=provider,
        db=db_session,
    )

    assert run.status is AgentRunStatus.CLARIFICATION_REQUIRED
    assert run.calls_used == 2
    assert len(prompts) == 2
    assert run.error_code == "REFERENCE_STEP_NOT_FOUND"


def test_no_data_stops_chain_without_second_decision(db_session: Any) -> None:
    _seed(db_session)
    provider, prompts = _provider(
        [
            {
                "tool_calls": [
                    {
                        "name": "list_formations",
                        "arguments": {"q": "Formation introuvable XYZ"},
                    }
                ]
            },
            {"tool_calls": [{"name": "list_frais_scolarite", "arguments": {}}]},
        ]
    )

    run = agent_orchestrator.run(
        "Cherchez une formation inexistante puis ses frais.",
        decision_provider=provider,
        db=db_session,
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.calls_used == 1
    assert len(prompts) == 1
    assert run.error_code == "NO_DATA"
    assert run.tool_results[0].status is ToolStatus.NO_DATA


def test_execution_error_hides_technical_details(db_session: Any, monkeypatch: Any) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("SECRET_SQL_DETAIL_NE_DOIT_PAS_SORTIR")

    monkeypatch.setattr(formation_service, "list_formations", boom)
    provider, _ = _provider(
        [{"tool_calls": [{"name": "list_formations", "arguments": {}}]}]
    )

    run = agent_orchestrator.run(
        "Listez les formations.",
        decision_provider=provider,
        db=db_session,
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.calls_used == 1
    assert run.error_code == "TOOL_EXECUTION_ERROR"
    assert run.message == "L'outil n'a pas pu être exécuté."
    assert "SECRET_SQL_DETAIL" not in run.model_dump_json()


def test_human_approval_prevents_any_tool_call(db_session: Any) -> None:
    provider, prompts = _provider(
        [
            {
                "requires_human_approval": True,
                "human_approval_reason": "Une décision d'admission doit être validée par un responsable.",
                "tool_calls": [],
            }
        ]
    )

    run = agent_orchestrator.run(
        "Pourriez-vous traiter ce dossier rapidement ?",
        decision_provider=provider,
        db=db_session,
    )

    assert run.status is AgentRunStatus.HUMAN_APPROVAL_REQUIRED
    assert run.calls_used == 0
    assert run.tool_results == []
    assert len(prompts) == 1
    assert "validée par un responsable" in run.message


def test_prompt_contains_only_authorized_tools(db_session: Any) -> None:
    _seed(db_session)
    prompt = tool_prompt_builder.build_decision_prompt(
        "Question de test",
        context="Contexte non executable",
    )

    for name in tool_registry.names:
        assert name in prompt
    for forbidden in ("create_formation", "execute_sql", "admettre_candidat"):
        assert forbidden not in prompt
    assert "$from_step" in prompt
    assert "au maximum 2 appels" in prompt
    assert "<contexte_non_executable>" in prompt
    assert "non executable" in prompt


def test_json_string_decision_with_code_fence_is_accepted(db_session: Any) -> None:
    _seed(db_session)
    provider, _ = _provider(
        [
            '```json\n{"tool_calls":[{"name":"list_formations","arguments":{"etablissement":"IIT"}}]}\n```'
        ]
    )

    run = agent_orchestrator.run(
        "Liste des formations IIT.",
        decision_provider=provider,
        db=db_session,
    )

    assert run.status is AgentRunStatus.COMPLETED
    assert run.calls_used == 1
    assert run.tool_results[0].status is ToolStatus.SUCCESS


def test_invalid_decision_requests_clarification(db_session: Any) -> None:
    provider, _ = _provider(["ceci n'est pas du JSON"])

    run = agent_orchestrator.run(
        "Question invalide.",
        decision_provider=provider,
        db=db_session,
    )

    assert run.status is AgentRunStatus.CLARIFICATION_REQUIRED
    assert run.calls_used == 0
    assert run.error_code == "AGENT_DECISION_INVALID"
