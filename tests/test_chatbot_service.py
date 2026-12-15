from types import SimpleNamespace

import httpx
import pytest

from app.core.config import settings
from app.core.errors import APIError
from app.services import colab_inference_client
from app.services import chatbot_service


def _configure_inference(monkeypatch) -> None:
    monkeypatch.setattr(settings, "CHATBOT_ENABLED", True)
    monkeypatch.setattr(settings, "COLAB_INFERENCE_URL", "https://example.ngrok.app/")
    monkeypatch.setattr(settings, "COLAB_INFERENCE_CHAT_ENDPOINT", "/chat")
    monkeypatch.setattr(settings, "COLAB_INFERENCE_API_KEY", "test-api-key")
    monkeypatch.setattr(settings, "COLAB_INFERENCE_TIMEOUT_SECONDS", 45)
    monkeypatch.setattr(settings, "COLAB_INFERENCE_HISTORY_LIMIT", 20)


def test_client_maps_messages_to_colab_contract(monkeypatch) -> None:
    _configure_inference(monkeypatch)
    captured = {}

    class Response:
        def raise_for_status(self):
            pass

        @staticmethod
        def json():
            return {"success": True, "answer": "Welcome!"}

    def fake_post(url, **kwargs):
        captured.update(url=url, **kwargs)
        return Response()

    monkeypatch.setattr(colab_inference_client.httpx, "post", fake_post)
    history = [
        SimpleNamespace(est_assistant=False, contenu="Hello"),
        SimpleNamespace(est_assistant=True, contenu="Hi, how can I help?"),
    ]
    answer = colab_inference_client.generate_answer(
        "Which programs are available?",
        history=[
            {"role": "assistant" if message.est_assistant else "user", "content": message.contenu}
            for message in history
        ],
        language="en",
    )

    assert answer == "Welcome!"
    assert captured["url"] == "https://example.ngrok.app/chat"
    assert captured["headers"] == {"X-API-Key": "test-api-key"}
    assert captured["timeout"] == 45
    assert captured["json"] == {
        "message": "Which programs are available?",
        "history": [
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi, how can I help?"},
        ],
        "language": "en",
    }


def test_colab_timeout_maps_to_service_unavailable(monkeypatch) -> None:
    _configure_inference(monkeypatch)

    def timeout(*args, **kwargs):
        request = httpx.Request("POST", "https://example.ngrok.app/chat")
        raise httpx.ReadTimeout("upstream timed out", request=request)

    monkeypatch.setattr(colab_inference_client.httpx, "post", timeout)
    with pytest.raises(APIError) as error:
        colab_inference_client.generate_answer("Hello", [])
    assert error.value.status_code == 503
    assert error.value.error_code == "CHATBOT_TIMEOUT"


def test_colab_rejects_empty_upstream_response(monkeypatch) -> None:
    _configure_inference(monkeypatch)

    class Response:
        def raise_for_status(self):
            pass

        @staticmethod
        def json():
            return {"success": True, "answer": "  "}

    monkeypatch.setattr(colab_inference_client.httpx, "post", lambda *args, **kwargs: Response())
    with pytest.raises(APIError) as error:
        colab_inference_client.generate_answer("Hello", [])
    assert error.value.status_code == 502
    assert error.value.error_code == "CHATBOT_INVALID_RESPONSE"


def _configure_llama(monkeypatch):
    monkeypatch.setattr(settings, "CHATBOT_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_PROVIDER", "llama_cpp")
    monkeypatch.setattr(settings, "LLM_BASE_URL", "http://llm:8080/v1")


def test_gemma_provider_receives_recent_history_and_retrieved_chunks(monkeypatch):
    _configure_llama(monkeypatch)
    monkeypatch.setattr(settings, "LLM_HISTORY_LIMIT", 1)
    captured = {}

    def retrieve(db, question):
        captured["db"] = db
        captured["question"] = question
        return [{"institution": "IIT", "content": "A preparatory class is required."}]

    def generate(messages, user_message, history, language=None):
        captured["messages"] = messages
        captured["history"] = history
        return "Grounded answer from IIT."

    monkeypatch.setattr(chatbot_service, "retrieve_relevant_chunks", retrieve)
    monkeypatch.setattr(chatbot_service, "generate", generate)
    db = object()
    history = [
        SimpleNamespace(est_assistant=False, contenu="Old question"),
        SimpleNamespace(est_assistant=True, contenu="Old answer"),
        SimpleNamespace(est_assistant=False, contenu="Recent question"),
    ]

    question = "Quels programmes sont disponibles ?"
    answer, chunks = chatbot_service.generate_reply(SimpleNamespace(), question, history, db=db)

    assert answer == "Grounded answer from IIT."
    assert chunks == [{"institution": "IIT", "content": "A preparatory class is required."}]
    assert captured["db"] is db
    assert captured["question"] == question
    assert captured["history"] == [{"role": "user", "content": "Recent question"}]
    assert "A preparatory class is required." in captured["messages"][-1]["content"]
    assert question in captured["messages"][-1]["content"]


def test_direct_glid_after_baccalaureate_uses_fixed_rule_without_model(monkeypatch):
    _configure_llama(monkeypatch)
    monkeypatch.setattr(chatbot_service, "retrieve_relevant_chunks", lambda db, question: [])
    monkeypatch.setattr(chatbot_service, "generate", lambda *args, **kwargs: pytest.fail("model should not be called"))

    answer, chunks = chatbot_service.generate_reply(
        SimpleNamespace(), "Can I enter GLID directly after my baccalaureate?", db=object()
    )

    assert "baccalaureate alone does not allow direct entry to GLID" in answer
    assert "preparatory pathway or an eligible licence" in answer
    assert chunks == []


def test_empty_retrieval_returns_unavailable_answer_without_model(monkeypatch):
    _configure_llama(monkeypatch)
    monkeypatch.setattr(chatbot_service, "retrieve_relevant_chunks", lambda db, question: [])
    monkeypatch.setattr(chatbot_service, "generate", lambda *args, **kwargs: pytest.fail("model should not be called"))

    answer, chunks = chatbot_service.generate_reply(
        SimpleNamespace(), "Tell me an institutional fact", db=object()
    )

    assert "could not find this information" in answer
    assert chunks == []


def test_specialization_list_is_built_only_from_retrieved_records(monkeypatch):
    _configure_llama(monkeypatch)
    chunks = [
        {
            "institution": "Institut International de Technologie (IIT)",
            "chunk_type": "specialization",
            "content": 'Élément: Science des Données et Intelligence Artificielle\n{ "code": "SDIA", "name": "Science des Données et Intelligence Artificielle" }',
        },
        {
            "institution": "Institut International de Technologie (IIT)",
            "chunk_type": "specialization",
            "content": 'Élément: MP2\nType: specialization\n"MP2"',
        },
    ]
    monkeypatch.setattr(chatbot_service, "retrieve_relevant_chunks", lambda db, question: chunks)
    monkeypatch.setattr(chatbot_service, "generate", lambda *args, **kwargs: pytest.fail("model should not be called"))

    answer, returned_chunks = chatbot_service.generate_reply(
        SimpleNamespace(), "شنوة الاختصاصات présentes في IIT؟", db=object()
    )

    assert "SDIA - Science des Données et Intelligence Artificielle" in answer
    assert "MP2" in answer
    assert "GLID" not in answer
    assert "ARSI" not in answer
    assert returned_chunks == chunks


def test_institution_comparison_reports_missing_source_details(monkeypatch):
    _configure_llama(monkeypatch)
    chunks = [
        {
            "institution": "Institut International de Technologie (IIT), Sfax",
            "chunk_type": "institution",
            "content": '{ "registration_fee": { "TND": 800 } }',
        },
        {
            "institution": "ISB",
            "chunk_type": "institution",
            "content": '{ "institution": "International School of Business (ISB), Sfax" }',
        },
    ]
    monkeypatch.setattr(chatbot_service, "retrieve_relevant_chunks", lambda db, question: chunks)
    monkeypatch.setattr(chatbot_service, "generate", lambda *args, **kwargs: pytest.fail("model should not be called"))

    answer, returned_chunks = chatbot_service.generate_reply(
        SimpleNamespace(), "What is the difference between IIT and ISB?", db=object()
    )

    assert "Institut International de Technologie" in answer
    assert "International School of Business" in answer
    assert "do not describe the schools' academic focus" in answer
    assert returned_chunks == chunks


def test_after_baccalaureate_lists_only_recorded_admission_conditions(monkeypatch):
    _configure_llama(monkeypatch)
    chunks = [
        {
            "institution": "IIT",
            "chunk_type": "formation",
            "content": 'Program data: { "name": "Cycle Preparatoire", "prerequisites": "Baccalauréat scientifique" }',
        },
        {
            "institution": "ISB",
            "chunk_type": "formation",
            "content": 'Program data: { "name": "Licence Gestion", "admission": "Baccalauréat" }',
        },
    ]
    monkeypatch.setattr(chatbot_service, "retrieve_relevant_chunks", lambda db, question: chunks)
    monkeypatch.setattr(chatbot_service, "generate", lambda *args, **kwargs: pytest.fail("model should not be called"))

    answer, returned_chunks = chatbot_service.generate_reply(
        SimpleNamespace(), "Quels sont les parcours possibles après le bac ?", db=object()
    )

    assert "Cycle Preparatoire (IIT)" in answer
    assert "Baccalauréat scientifique" in answer
    assert "Licence Gestion (ISB)" in answer
    assert "le bac seul ne donne pas accès directement à GLID ou SDIA" in answer
    assert returned_chunks == chunks
