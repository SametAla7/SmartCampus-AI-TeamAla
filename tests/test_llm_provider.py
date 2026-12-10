from app.core.config import settings
from app.services.llm_provider import LlamaCppProvider


def test_llama_cpp_provider_uses_openai_compatible_chat_completions(monkeypatch):
    monkeypatch.setattr(settings, "LLM_BASE_URL", "http://llm:8080/v1/")
    monkeypatch.setattr(settings, "LLM_MODEL", "iit-isb-gemma2")
    monkeypatch.setattr(settings, "LLM_API_KEY", "local-test-key")
    monkeypatch.setattr(settings, "LLM_TIMEOUT_SECONDS", 90)
    monkeypatch.setattr(settings, "LLM_MAX_TOKENS", 300)
    monkeypatch.setattr(settings, "LLM_TEMPERATURE", 0.3)
    captured = {}

    class Response:
        def raise_for_status(self):
            pass

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": "Réponse générée."}}]}

    def fake_post(url, **kwargs):
        captured.update(url=url, **kwargs)
        return Response()

    monkeypatch.setattr("app.services.llm_provider.httpx.post", fake_post)
    messages = [{"role": "user", "content": "Question"}]

    assert LlamaCppProvider().generate(messages) == "Réponse générée."
    assert captured["url"] == "http://llm:8080/v1/chat/completions"
    assert captured["headers"] == {"Authorization": "Bearer local-test-key"}
    assert captured["timeout"] == 90
    assert captured["json"] == {
        "model": "iit-isb-gemma2",
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": 300,
        "stream": False,
    }
