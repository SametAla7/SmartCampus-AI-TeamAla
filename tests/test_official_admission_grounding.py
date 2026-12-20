"""Phase 2 - conditions d'admission sourcées uniquement depuis les services officiels."""

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from app.models.condition_admission import ConditionAdmission
from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.publication import PublicationStatut
from app.schemas.tool_calling import AgentDecision, ToolExecutionContext, ToolStatus
from app.services import agent_chat, chatbot_service, grounding_policy
from app.services.agent_router import AgentRoute, route_question
from app.services.tool_registry import tool_registry


def _seed_formation(db_session: Any) -> Parcours:
    formation = Parcours(
        nom="Informatique",
        description="Formation IIT",
        etablissement=ParcoursEtablissement.IIT,
    )
    db_session.add(formation)
    db_session.flush()
    return formation


def _seed_condition(
    db_session: Any,
    *,
    statut: PublicationStatut,
    titre: str,
    description: str,
) -> ConditionAdmission:
    formation = _seed_formation(db_session)
    now = datetime.now(timezone.utc)
    condition = ConditionAdmission(
        id=uuid4(),
        titre=titre,
        description=description,
        type_condition="Diplôme",
        niveau_requis="Bac",
        documents_demandes="Relevé de notes",
        formation_id=formation.id,
        statut=statut,
        valid_from=now - timedelta(days=1),
        valid_until=now + timedelta(days=30),
    )
    db_session.add(condition)
    db_session.commit()
    return condition


def _run_condition_tool(db_session: Any, arguments: dict[str, Any]) -> Any:
    return tool_registry.execute(
        "list_conditions_admission",
        arguments,
        ToolExecutionContext(db=db_session, previous_results=[]),
    )


def _patch_agent(
    monkeypatch: Any,
    decisions: list[Any],
    *,
    final_reply: str = "Réponses officielles : Informatique.",
) -> dict[str, list[Any]]:
    monkeypatch.setattr(chatbot_service, "is_chatbot_configured", lambda: True)
    monkeypatch.setattr(chatbot_service, "_retrieve_chunks", lambda question, db=None: [])
    calls: dict[str, list[Any]] = {"decisions": [], "generations": []}
    iterator = iter(decisions)

    def fake_decision(prompt: str) -> Any:
        calls["decisions"].append(prompt)
        raw = next(iterator, {"tool_calls": []})
        if isinstance(raw, dict) and "tool_calls" in raw:
            return AgentDecision.model_validate(raw)
        return raw

    def fake_generate(messages: Any, user_message: str, history: Any, language: str | None = None) -> str:
        calls["generations"].append(messages)
        return final_reply

    monkeypatch.setattr(agent_chat.llm_provider, "generate_agent_decision", fake_decision)
    monkeypatch.setattr(agent_chat.llm_provider, "generate", fake_generate)
    return calls


def _ask(question: str, db_session: Any) -> tuple[str, list[dict], bool]:
    return chatbot_service.generate_grounded_reply(
        conversation=None,
        contenu=question,
        history=[],
        official_context="",
        language="fr",
        db=db_session,
    )


def _prompt_text(messages: list[dict[str, str]]) -> str:
    return "\n".join(item["content"] for item in messages)


def test_published_condition_is_retrieved_from_official_service(db_session: Any) -> None:
    condition = _seed_condition(
        db_session,
        statut=PublicationStatut.PUBLISHED,
        titre="Accès direct GLID",
        description="Parcours préparatoire officiel publié",
    )

    result = _run_condition_tool(db_session, {"q": "GLID"})

    assert result.status is ToolStatus.SUCCESS
    assert result.data["items"][0]["titre"] == condition.titre
    assert result.data["items"][0]["description"] == condition.description


def test_unpublished_condition_is_not_retrieved(db_session: Any) -> None:
    _seed_condition(
        db_session,
        statut=PublicationStatut.DRAFT,
        titre="Condition secrète GLID",
        description="Règle non publiée",
    )

    result = _run_condition_tool(db_session, {"q": "GLID"})

    assert result.status is ToolStatus.NO_DATA
    assert result.data["items"] == []
    assert "Règle non publiée" not in str(result.data)


def test_absent_condition_returns_no_data_without_generation(
    monkeypatch: Any, db_session: Any
) -> None:
    question = "Quelles sont les conditions d'admission en GLID ?"
    calls = _patch_agent(
        monkeypatch,
        [
            {"tool_calls": [{"name": "list_conditions_admission", "arguments": {"q": "GLID"}}]},
            {"tool_calls": []},
        ],
        final_reply="Une règle inventée par le modèle.",
    )

    assert route_question(question) is AgentRoute.AGENT
    reply, _chunks, no_source = _ask(question, db_session)

    assert "aucune donnée officielle" in reply.lower()
    assert no_source is True
    assert calls["generations"] == []
    assert "règle inventée" not in reply


def test_unpublished_condition_is_not_communicated_to_user(
    monkeypatch: Any, db_session: Any
) -> None:
    _seed_condition(
        db_session,
        statut=PublicationStatut.DRAFT,
        titre="Condition secrète GLID",
        description="Règle non publiée",
    )
    question = "Quelles sont les conditions d'admission en GLID ?"
    calls = _patch_agent(
        monkeypatch,
        [
            {"tool_calls": [{"name": "list_conditions_admission", "arguments": {"q": "GLID"}}]},
            {"tool_calls": []},
        ],
    )

    reply, _chunks, no_source = _ask(question, db_session)

    assert "Condition secrète" not in reply
    assert "Règle non publiée" not in reply
    assert "aucune donnée officielle" in reply.lower()
    assert no_source is True
    assert calls["generations"] == []


def test_published_condition_is_traceable_to_tool_result(
    monkeypatch: Any, db_session: Any
) -> None:
    _seed_condition(
        db_session,
        statut=PublicationStatut.PUBLISHED,
        titre="Accès direct GLID",
        description="Parcours préparatoire officiel publié",
    )
    final_reply = "Réponses officielles : Parcours préparatoire officiel publié."
    calls = _patch_agent(
        monkeypatch,
        [
            {"tool_calls": [{"name": "list_conditions_admission", "arguments": {"q": "GLID"}}]},
            {"tool_calls": []},
        ],
        final_reply=final_reply,
    )

    reply, _chunks, no_source = _ask("Quelles sont les conditions d'admission en GLID ?", db_session)

    assert reply == final_reply
    assert no_source is False
    prompt = _prompt_text(calls["generations"][0])
    assert "RESULTATS METIER AUTORISES" in prompt
    assert "list_conditions_admission (etape 0)" in prompt
    assert "Parcours préparatoire officiel publié" in prompt


def test_hallucinated_rule_is_replaced_by_authorized_data(
    monkeypatch: Any, db_session: Any
) -> None:
    _seed_condition(
        db_session,
        statut=PublicationStatut.PUBLISHED,
        titre="Accès direct GLID",
        description="Condition officielle GLID",
    )
    calls = _patch_agent(
        monkeypatch,
        [
            {"tool_calls": [{"name": "list_conditions_admission", "arguments": {"q": "GLID"}}]},
            {"tool_calls": []},
        ],
        final_reply="Il faut obligatoirement un parcours préparatoire non officiel.",
    )

    reply, _chunks, _no_source = _ask("Quelles sont les conditions d'admission en GLID ?", db_session)

    assert "parcours préparatoire non officiel" not in reply
    assert "Voici les données officielles disponibles" in reply
    assert "Condition officielle GLID" in reply
    assert len(calls["generations"]) == 1


def test_old_hardcoded_bac_rule_is_absent_without_source() -> None:
    assert not hasattr(grounding_policy, "_direct_bac_rule")

    answer = grounding_policy.maybe_answer_without_model(
        "Le bac seul permet-il d'entrer directement en GLID ?", []
    )

    assert answer is not None
    lowered = answer.casefold()
    assert "ne permet pas" not in lowered
    assert "parcours préparatoire" not in lowered
    assert "licence admissible" not in lowered
    assert "glid" not in lowered
    assert "iit" not in lowered


def test_source_backed_admission_answer_does_not_add_institutional_rule() -> None:
    question = "Le bac seul permet-il d'entrer directement en GLID ?"
    chunks = [
        {
            "chunk_type": "formation",
            "institution": "IIT",
            "content": '{"name":"Informatique","admission":"Baccalauréat scientifique"}',
        }
    ]

    answer = grounding_policy.maybe_answer_without_model(question, chunks)

    assert "Baccalauréat scientifique" in answer
    assert "GLID" not in answer
    assert "parcours préparatoire" not in answer.casefold()
    assert "licence admissible" not in answer.casefold()


def test_existing_formations_tool_path_is_preserved(
    monkeypatch: Any, db_session: Any
) -> None:
    _seed_formation(db_session)
    calls = _patch_agent(
        monkeypatch,
        [
            {"tool_calls": [{"name": "list_formations", "arguments": {"etablissement": "IIT"}}]},
            {"tool_calls": []},
        ],
        final_reply="Réponses officielles : Informatique.",
    )

    reply, _chunks, no_source = _ask("Quelles formations IIT sont disponibles ?", db_session)

    assert reply == "Réponses officielles : Informatique."
    assert no_source is False
    assert calls["generations"]
