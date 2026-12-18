"""Phase 3 - validation déterministe des réponses finales de l'agent."""

from typing import Any
from uuid import uuid4

import pytest

from app.models.parcours import Parcours, ParcoursEtablissement
from app.schemas.tool_calling import AgentDecision, ToolResult, ToolStatus
from app.services import agent_chat, chatbot_service, prompt_builder
from app.services.grounded_answer_validator import grounded_answer_validator
from app.services.tool_result_formatter import tool_result_formatter


def _result(tool: str, data: dict[str, Any]) -> ToolResult:
    return ToolResult(
        step=0,
        tool=tool,
        status=ToolStatus.SUCCESS,
        data=data,
        reference_fields=[],
    )


def test_accepted_reply_contains_only_retrieved_facts() -> None:
    authorized = [
        _result(
            "list_formations",
            {"items": [{"nom": "Informatique", "etablissement": "IIT"}]},
        ),
        _result(
            "list_frais_scolarite",
            {"items": [{"montant": 5000, "devise": "TND"}]},
        ),
    ]

    validation = grounded_answer_validator.validate(
        "Réponses officielles : Informatique, 5000 TND.",
        authorized=authorized,
    )

    assert validation.accepted
    assert validation.reason is None


def test_real_value_with_invented_claim_is_rejected() -> None:
    authorized = [
        _result(
            "list_conditions_admission",
            {"items": [{"titre": "Baccalauréat scientifique"}]},
        )
    ]

    validation = grounded_answer_validator.validate(
        "La condition officielle est Baccalauréat scientifique. "
        "Il faut aussi un parcours préparatoire non officiel.",
        authorized=authorized,
    )

    assert not validation.accepted
    assert validation.reason == "UNSUPPORTED_CLAIM"


def test_absent_admission_condition_is_rejected() -> None:
    authorized = [
        _result(
            "list_conditions_admission",
            {"items": [{"titre": "Baccalauréat scientifique"}]},
        )
    ]

    validation = grounded_answer_validator.validate(
        "Une licence spéciale est obligatoire pour les étudiants étrangers.",
        authorized=authorized,
    )

    assert not validation.accepted
    assert validation.reason == "UNSUPPORTED_CLAIM"


def test_invented_tuition_fee_is_rejected() -> None:
    authorized = [
        _result(
            "list_frais_scolarite",
            {"items": [{"montant": 5000, "devise": "TND"}]},
        )
    ]

    validation = grounded_answer_validator.validate(
        "Les frais sont de 9000 TND.",
        authorized=authorized,
    )

    assert not validation.accepted
    assert validation.reason == "UNSUPPORTED_NUMBER"


def test_contradictory_reply_is_rejected() -> None:
    authorized = [
        _result(
            "list_frais_scolarite",
            {"items": [{"montant": 5000, "devise": "TND"}]},
        )
    ]

    validation = grounded_answer_validator.validate(
        "Les frais sont de 5000 TND, et non de 6000 TND.",
        authorized=authorized,
    )

    assert not validation.accepted
    assert validation.reason == "UNSUPPORTED_NUMBER"


def test_empty_tool_results_never_produce_positive_information(
    monkeypatch: Any, db_session: Any
) -> None:
    monkeypatch.setattr(chatbot_service, "is_chatbot_configured", lambda: True)
    monkeypatch.setattr(chatbot_service, "_retrieve_chunks", lambda question, db=None: [])
    decisions = iter(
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
        ]
    )

    def fake_decision(prompt: str) -> AgentDecision:
        return AgentDecision.model_validate(next(decisions))

    def fake_generate(*args: Any, **kwargs: Any) -> str:
        pytest.fail("Aucune génération ne doit avoir lieu sans résultat officiel.")

    monkeypatch.setattr(agent_chat.llm_provider, "generate_agent_decision", fake_decision)
    monkeypatch.setattr(agent_chat.llm_provider, "generate", fake_generate)

    reply, _chunks, no_source = chatbot_service.generate_grounded_reply(
        conversation=None,
        contenu="Quels sont les frais pour 2099-2100 ?",
        history=[],
        official_context="",
        language="fr",
        db=db_session,
    )

    assert "aucune donnée officielle" in reply.lower()
    assert no_source is True


def test_rag_and_api_provenance_remain_distinct() -> None:
    api = [
        _result(
            "list_frais_scolarite",
            {"items": [{"description": "Frais officiels"}]},
        )
    ]
    rag = [{"institution": "IIT", "content": "La bibliothèque est ouverte."}]

    assert grounded_answer_validator.validate(
        "Selon l'API, les frais officiels sont disponibles.",
        authorized=api,
    ).accepted
    assert not grounded_answer_validator.validate(
        "Selon l'API, la bibliothèque est ouverte.",
        chunks=rag,
    ).accepted
    assert not grounded_answer_validator.validate(
        "Selon le document, les frais officiels sont disponibles.",
        authorized=api,
    ).accepted
    assert grounded_answer_validator.validate(
        "Selon le document, la bibliothèque est ouverte.",
        chunks=rag,
    ).accepted

    messages = prompt_builder.build_messages(
        "Question",
        rag,
        [],
        official_context="",
        tool_context=tool_result_formatter.format_for_final_answer(api),
    )
    prompt = messages[-1]["content"]
    assert "PROVENANCE : API" in prompt
    assert "PROVENANCE : RAG" in prompt


def test_formatter_keeps_provenance_on_tool_results() -> None:
    result = _result("list_formations", {"items": [{"nom": "Informatique"}]})

    formatted = tool_result_formatter.format_for_chatbot([result])
    assert formatted["tool_results"][0]["provenance"] == "api"
    assert "PROVENANCE : API" in tool_result_formatter.format_for_final_answer([result])


def test_source_backed_arabic_reply_is_preserved() -> None:
    chunks = [{"institution": "IIT", "content": "القبول يعتمد على شهادة البكالوريا."}]

    validation = grounded_answer_validator.validate(
        "القبول يعتمد على شهادة البكالوريا.",
        chunks=chunks,
    )

    assert validation.accepted


def test_existing_agent_formations_path_is_preserved(
    monkeypatch: Any, db_session: Any
) -> None:
    formation = Parcours(
        nom="Informatique",
        description="Formation IIT",
        etablissement=ParcoursEtablissement.IIT,
    )
    db_session.add(formation)
    db_session.commit()
    final_reply = "Réponses officielles : Informatique."
    monkeypatch.setattr(chatbot_service, "is_chatbot_configured", lambda: True)
    monkeypatch.setattr(chatbot_service, "_retrieve_chunks", lambda question, db=None: [])
    decisions = iter(
        [
            {"tool_calls": [{"name": "list_formations", "arguments": {"etablissement": "IIT"}}]},
            {"tool_calls": []},
        ]
    )

    def fake_decision(prompt: str) -> AgentDecision:
        return AgentDecision.model_validate(next(decisions))

    def fake_generate(*args: Any, **kwargs: Any) -> str:
        return final_reply

    monkeypatch.setattr(agent_chat.llm_provider, "generate_agent_decision", fake_decision)
    monkeypatch.setattr(agent_chat.llm_provider, "generate", fake_generate)

    reply, _chunks, no_source = chatbot_service.generate_grounded_reply(
        conversation=None,
        contenu="Quelles formations IIT sont disponibles ?",
        history=[],
        official_context="",
        language="fr",
        db=db_session,
    )

    assert reply == final_reply
    assert no_source is False
