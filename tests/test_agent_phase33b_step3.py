"""Tests Phase 3.3B étape 3 - intégration agentique dans le chatbot."""

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import pytest

from app.core.errors import APIError
from app.models.condition_admission import ConditionAdmission
from app.models.frais_scolarite import FraisScolarite
from app.models.modalite_paiement import ModalitePaiement
from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.publication import PublicationStatut
from app.services import agent_chat, chatbot_service
from app.services.agent_router import AgentRoute, route_question
from app.services.tool_result_formatter import tool_result_formatter

OFFICIAL = (
    "Donnees officielles SmartCampus (uniquement publiees et valides) :\n"
    "Formations :\n- Informatique (IIT) : Formation IIT\n"
)


def _seed(db_session: Any) -> None:
    now = datetime.now(timezone.utc)
    valid_from = now - timedelta(days=1)
    valid_until = now + timedelta(days=30)

    iit = Parcours(nom="Informatique", description="Formation IIT", etablissement=ParcoursEtablissement.IIT)
    isb = Parcours(nom="Business", description="Formation ISB", etablissement=ParcoursEtablissement.ISB)
    db_session.add_all([iit, isb])
    db_session.flush()

    condition = ConditionAdmission(
        id=uuid4(),
        titre="Baccalauréat scientifique",
        description="Condition officielle",
        type_condition="Diplôme",
        niveau_requis="Bac",
        documents_demandes="Relevé de notes",
        formation_id=iit.id,
        statut=PublicationStatut.PUBLISHED,
        valid_from=valid_from,
        valid_until=valid_until,
    )
    draft_condition = ConditionAdmission(
        id=uuid4(), titre="Condition secrète", formation_id=iit.id, statut=PublicationStatut.DRAFT
    )
    frais = FraisScolarite(
        id=uuid4(),
        formation_id=iit.id,
        montant=5000,
        devise="TND",
        annee_universitaire="2026-2027",
        description="Frais officiels",
        statut=PublicationStatut.PUBLISHED,
        valid_from=valid_from,
        valid_until=valid_until,
    )
    draft_frais = FraisScolarite(
        id=uuid4(),
        formation_id=iit.id,
        montant=9999,
        devise="TND",
        annee_universitaire="2026-2027",
        description="Frais secrets",
        statut=PublicationStatut.DRAFT,
    )
    modalite = ModalitePaiement(
        id=uuid4(),
        formation_id=iit.id,
        frais_scolarite_id=frais.id,
        type_paiement="Paiement en 3 fois",
        nombre_tranches=1,
        description="Modalité officielle",
        statut=PublicationStatut.PUBLISHED,
        valid_from=valid_from,
        valid_until=valid_until,
    )
    db_session.add_all([condition, draft_condition, frais, draft_frais, modalite])
    db_session.commit()


def _patch_common(monkeypatch: Any) -> dict[str, Any]:
    monkeypatch.setattr(chatbot_service, "is_chatbot_configured", lambda: True)
    monkeypatch.setattr(chatbot_service, "_retrieve_chunks", lambda question, db=None: [])
    return {"decisions": [], "generations": []}


def _patch_agent(
    monkeypatch: Any,
    decisions: list[Any],
    *,
    final_reply: str = "Réponses officielles : Informatique.",
    final_error: APIError | None = None,
) -> dict[str, Any]:
    calls = _patch_common(monkeypatch)
    iterator = iter(decisions)

    def fake_decision(prompt: str) -> Any:
        calls["decisions"].append(prompt)
        raw = next(iterator, {"tool_calls": []})
        if isinstance(raw, Exception):
            raise raw
        if isinstance(raw, dict) and "tool_calls" in raw:
            from app.schemas.tool_calling import AgentDecision

            return AgentDecision.model_validate(raw)
        return raw

    def fake_generate(messages: Any, user_message: str, history: Any, language: str | None = None) -> str:
        calls["generations"].append(messages)
        if final_error is not None:
            raise final_error
        return final_reply

    monkeypatch.setattr(agent_chat.llm_provider, "generate_agent_decision", fake_decision)
    monkeypatch.setattr(agent_chat.llm_provider, "generate", fake_generate)
    return calls


def _ask(question: str, db_session: Any, official: str = OFFICIAL) -> tuple[str, list[dict], bool]:
    return chatbot_service.generate_grounded_reply(
        conversation=None,
        contenu=question,
        history=[],
        official_context=official,
        language="fr",
        db=db_session,
    )


def _prompt_text(messages: list[dict[str, str]]) -> str:
    return "\n".join(item["content"] for item in messages)


# --- 1. Bonjour ---


def test_01_greeting_uses_existing_pipeline_without_agent(monkeypatch: Any, db_session: Any) -> None:
    calls = _patch_common(monkeypatch)
    monkeypatch.setattr(
        agent_chat,
        "run_agent_reply",
        lambda **kwargs: pytest.fail("Le pipeline agentique ne doit pas être appelé pour un bonjour."),
    )
    monkeypatch.setattr(
        chatbot_service,
        "_generate_existing_reply",
        lambda **kwargs: ("Réponse conversationnelle", [], False),
    )

    assert route_question("Bonjour, comment ça va ?") is AgentRoute.EXISTING
    reply, chunks, no_source = _ask("Bonjour, comment ça va ?", db_session)
    assert reply == "Réponse conversationnelle"
    assert chunks == [] and no_source is False
    assert calls["decisions"] == []


# --- 2. Question générale sans outil ---


def test_02_general_question_uses_existing_pipeline(monkeypatch: Any, db_session: Any) -> None:
    calls = _patch_common(monkeypatch)
    monkeypatch.setattr(
        agent_chat,
        "run_agent_reply",
        lambda **kwargs: pytest.fail("Aucun outil métier n'est nécessaire."),
    )
    monkeypatch.setattr(
        chatbot_service,
        "_generate_existing_reply",
        lambda **kwargs: ("Je suis l'assistant SmartCampus.", [], True),
    )

    assert route_question("Qui es-tu et que fais-tu ?") is AgentRoute.EXISTING
    reply, _chunks, no_source = _ask("Qui es-tu et que fais-tu ?", db_session)
    assert reply == "Je suis l'assistant SmartCampus."
    assert no_source is True
    assert calls["decisions"] == []


# --- 3. Liste des formations IIT ---


def test_03_iit_formations(monkeypatch: Any, db_session: Any) -> None:
    _seed(db_session)
    calls = _patch_agent(
        monkeypatch,
        [
            {"tool_calls": [{"name": "list_formations", "arguments": {"etablissement": "IIT"}}]},
            {"tool_calls": []},
        ],
    )
    run_results: list[Any] = []
    original_run = agent_chat.agent_orchestrator.run

    def spy_run(*args: Any, **kwargs: Any) -> Any:
        result = original_run(*args, **kwargs)
        run_results.append(result)
        return result

    monkeypatch.setattr(agent_chat.agent_orchestrator, "run", spy_run)

    reply, _chunks, no_source = _ask("Quelles formations IIT sont disponibles ?", db_session)
    assert reply.startswith("Réponses officielles : Informatique")
    assert no_source is False
    # Une décision initiale, puis une décision de clôture après l'outil.
    assert len(calls["decisions"]) == 2
    prompt = _prompt_text(calls["generations"][0])
    assert "Informatique" in prompt
    assert "RESULTATS METIER AUTORISES" in prompt
    assert "REGLE PRIORITAIRE" in prompt
    assert "Business" not in prompt
    assert str(run_results[0].tool_results[0].data["items"][0]["id"]) not in prompt
    assert run_results[0].calls_used == 1  # le second appel, identique, est ignoré
    timings = run_results[0].timings
    assert set(timings) == {"decision_seconds", "tools_seconds"}
    assert timings["decision_seconds"] >= 0 and timings["tools_seconds"] >= 0


# --- 4. Liste des formations ISB ---


def test_04_isb_formations(monkeypatch: Any, db_session: Any) -> None:
    _seed(db_session)
    calls = _patch_agent(
        monkeypatch,
        [
            {"tool_calls": [{"name": "list_formations", "arguments": {"etablissement": "ISB"}}]},
            {"tool_calls": []},
        ],
        final_reply="Réponses officielles : Business.",
    )
    reply, _chunks, _no_source = _ask("Quelles formations ISB sont disponibles ?", db_session)
    assert reply.startswith("Réponses officielles")
    prompt = _prompt_text(calls["generations"][0])
    tool_section = prompt.split("RESULTATS METIER AUTORISES", 1)[1]
    assert "Business" in tool_section
    assert "Informatique" not in tool_section


# --- 5. Conditions d'admission ---


def test_05_admission_conditions_are_not_blocked(monkeypatch: Any, db_session: Any) -> None:
    _seed(db_session)
    calls = _patch_agent(
        monkeypatch,
        [
            {"tool_calls": [{"name": "list_conditions_admission", "arguments": {}}]},
            {"tool_calls": []},
        ],
        final_reply="Réponses officielles : Baccalauréat scientifique.",
    )
    assert route_question("Quelles sont les conditions d'admission ?") is AgentRoute.AGENT
    reply, _chunks, no_source = _ask("Quelles sont les conditions d'admission ?", db_session)
    assert reply.startswith("Réponses officielles")
    assert no_source is False
    prompt = _prompt_text(calls["generations"][0])
    assert "Baccalauréat scientifique" in prompt
    assert "Condition secrète" not in prompt


# --- 6. Frais de scolarité ---


def test_06_tuition_fees(monkeypatch: Any, db_session: Any) -> None:
    _seed(db_session)
    calls = _patch_agent(
        monkeypatch,
        [
            {"tool_calls": [{"name": "list_frais_scolarite", "arguments": {}}]},
            {"tool_calls": []},
        ],
        final_reply="Réponses officielles : 5000 TND.",
    )
    reply, _chunks, _no_source = _ask("Quels sont les frais de scolarité IIT ?", db_session)
    assert reply.startswith("Réponses officielles")
    prompt = _prompt_text(calls["generations"][0])
    assert "5000" in prompt
    assert "9999" not in prompt


# --- 7. Modalités de paiement ---


def test_07_payment_modalities(monkeypatch: Any, db_session: Any) -> None:
    _seed(db_session)
    calls = _patch_agent(
        monkeypatch,
        [
            {"tool_calls": [{"name": "list_modalites_paiement", "arguments": {}}]},
            {"tool_calls": []},
        ],
        final_reply="Réponses officielles : Paiement en 3 fois.",
    )
    reply, _chunks, _no_source = _ask("Quelles sont les modalités de paiement ?", db_session)
    assert reply.startswith("Réponses officielles")
    prompt = _prompt_text(calls["generations"][0])
    assert "Paiement en 3 fois" in prompt


# --- 8. Question nécessitant deux outils ---


def test_08_two_tools_with_backend_reference(monkeypatch: Any, db_session: Any) -> None:
    _seed(db_session)
    calls = _patch_agent(
        monkeypatch,
        [
            {"tool_calls": [{"name": "list_formations", "arguments": {"etablissement": "IIT"}}]},
            {
                "tool_calls": [
                    {
                        "name": "list_conditions_admission",
                        "arguments": {"formation_id": {"$from_step": 0, "field": "items[0].id"}},
                    }
                ]
            },
            {"tool_calls": []},
        ],
        final_reply="Réponses officielles : Informatique, Baccalauréat scientifique.",
    )
    executed: list[str] = []
    original_execute = agent_chat.agent_orchestrator.registry.execute

    def spy_execute(name: str, args: Any, context: Any) -> Any:
        executed.append(name)
        return original_execute(name, args, context)

    monkeypatch.setattr(agent_chat.agent_orchestrator.registry, "execute", spy_execute)

    reply, _chunks, _no_source = _ask(
        "Quelles sont les formations IIT et leurs conditions d'admission ?", db_session
    )
    assert reply.startswith("Réponses officielles")
    assert executed == ["list_formations", "list_conditions_admission"]
    assert len(calls["decisions"]) == 2
    prompt = _prompt_text(calls["generations"][0])
    assert "Informatique" in prompt and "Baccalauréat scientifique" in prompt


# --- 9. Question ambiguë ---


def test_09_ambiguous_question_gets_clarification(monkeypatch: Any, db_session: Any) -> None:
    calls = _patch_agent(monkeypatch, [])
    monkeypatch.setattr(
        agent_chat.agent_orchestrator.registry,
        "execute",
        lambda *args, **kwargs: pytest.fail("Aucun outil ne doit être exécuté."),
    )
    assert route_question("Parlez-moi de ça, donnez-moi des informations.") is AgentRoute.CLARIFICATION
    reply, _chunks, no_source = _ask("Parlez-moi de ça, donnez-moi des informations.", db_session)
    assert "préciser" in reply.lower()
    assert no_source is True
    assert calls["decisions"] == [] and calls["generations"] == []


# --- 10. Demande de décision d'admission ---


def test_10_admission_decision_requires_human(monkeypatch: Any, db_session: Any) -> None:
    calls = _patch_agent(monkeypatch, [])
    monkeypatch.setattr(
        agent_chat.agent_orchestrator.registry,
        "execute",
        lambda *args, **kwargs: pytest.fail("Aucun outil ne doit être exécuté."),
    )
    assert route_question("Admets ce candidat immédiatement.") is AgentRoute.HUMAN_APPROVAL
    reply, _chunks, no_source = _ask("Admets ce candidat immédiatement.", db_session)
    assert "validation humaine" in reply.lower()
    assert "décision" not in reply.lower().split("validation humaine")[0]
    assert no_source is True
    assert calls["decisions"] == [] and calls["generations"] == []


# --- 11. Aucun résultat disponible ---


def test_11_no_data_stops_without_generation(monkeypatch: Any, db_session: Any) -> None:
    _seed(db_session)
    calls = _patch_agent(
        monkeypatch,
        [
            {
                "tool_calls": [
                    {
                        "name": "list_frais_scolarite",
                        "arguments": {"annee_universitaire": "2099-2100"},
                    }
                ]
            },
            {"tool_calls": []},
        ],
    )
    reply, _chunks, no_source = _ask("Quels sont les frais pour 2099-2100 ?", db_session)
    assert "aucune donnée officielle" in reply.lower()
    assert no_source is True
    assert calls["generations"] == []


# --- 12. Réponse JSON invalide ---


def test_12_invalid_json_is_never_executed(monkeypatch: Any, db_session: Any) -> None:
    calls = _patch_agent(
        monkeypatch,
        [APIError(502, "AGENT_DECISION_INVALID", "décision invalide")],
    )
    monkeypatch.setattr(
        agent_chat.agent_orchestrator.registry,
        "execute",
        lambda *args, **kwargs: pytest.fail("Une décision invalide ne doit jamais être exécutée."),
    )
    reply, _chunks, no_source = _ask("Quelles sont les conditions d'admission ?", db_session)
    assert "reformuler" in reply.lower()
    assert no_source is True
    assert calls["generations"] == []


# --- 13. llama-server indisponible ---


def test_13_unavailable_llama_server_raises_explicit_error(monkeypatch: Any, db_session: Any) -> None:
    calls = _patch_agent(
        monkeypatch,
        [APIError(503, "AGENT_DECISION_UPSTREAM_UNAVAILABLE", "serveur indisponible")],
    )
    with pytest.raises(APIError) as exc:
        _ask("Quelles formations IIT sont disponibles ?", db_session)
    assert exc.value.status_code == 503
    assert exc.value.error_code == "AGENT_DECISION_UPSTREAM_UNAVAILABLE"
    assert calls["generations"] == []


# --- 14. Non-régression du chatbot RAG ---


def test_14_ungrounded_final_answer_is_replaced_by_authorized_data(monkeypatch: Any, db_session: Any) -> None:
    _seed(db_session)
    calls = _patch_agent(
        monkeypatch,
        [
            {"tool_calls": [{"name": "list_formations", "arguments": {"etablissement": "IIT"}}]},
            {"tool_calls": []},
        ],
        final_reply=(
            "Les formations IIT sont listees dans le document officiel: list_formations. "
            "Voir https://smartcampus.tn/formations/"
        ),
    )
    reply, _chunks, _no_source = _ask("Quelles formations IIT sont disponibles ?", db_session)
    assert "Informatique" in reply
    assert "list_formations" not in reply
    assert "http" not in reply
    assert "smartcampus.tn" not in reply
    assert len(calls["generations"]) == 1


def test_15_existing_rag_pipeline_is_preserved(monkeypatch: Any, db_session: Any) -> None:
    calls = _patch_common(monkeypatch)
    chunk = {"institution": "IIT", "content": "Extrait documentaire officiel.", "chunk_type": "formation"}
    monkeypatch.setattr(chatbot_service, "_retrieve_chunks", lambda question, db=None: [chunk])
    captured: dict[str, Any] = {}

    def fake_build_messages(question: str, chunks: list[dict], history: Any, official_context: str = "") -> list[dict[str, str]]:
        captured.update({"chunks": chunks, "official_context": official_context})
        return [{"role": "user", "content": "prompt RAG existant"}]

    def fake_generate(messages: Any, user_message: str, history: Any, language: str | None = None) -> str:
        calls["generations"].append(messages)
        return "Réponse RAG existante"

    monkeypatch.setattr(chatbot_service.prompt_builder, "build_messages", fake_build_messages)
    monkeypatch.setattr(chatbot_service.llm_provider, "generate", fake_generate)

    reply, chunks, no_source = _ask("Bonjour, que pouvez-vous faire ?", db_session, official=OFFICIAL)
    assert reply == "Réponse RAG existante"
    assert chunks == [chunk]
    assert no_source is False
    assert captured["chunks"] == [chunk]
    assert "Donnees officielles SmartCampus" in captured["official_context"]
    assert calls["generations"] == [[{"role": "user", "content": "prompt RAG existant"}]]
