"""Tests Phase 3.3B étape 2 - décisions JSON contraintes du LLM provider."""

import json
from typing import Any

import httpx
import pytest

from app.core.errors import APIError
from app.core.config import settings
from app.schemas.tool_calling import AGENT_TEXT_MAX_LENGTH, AgentDecision
from app.services import llm_provider
from app.services.llm_provider import (
    AGENT_DECISION_MAX_TOKENS,
    LlamaCppProvider,
    agent_decision_schema,
    generate,
)


class FakeResponse:
    """Réponse httpx minimale pour les tests unitaires."""

    def __init__(self, payload: dict[str, Any], status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)
        self.request = httpx.Request("POST", "http://llm.test/v1/chat/completions")

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "http error", request=self.request, response=self
            )

    def json(self) -> dict[str, Any]:
        return self._payload


def _completion(content: str, *, finish_reason: str = "stop") -> dict[str, Any]:
    return {
        "choices": [
            {
                "finish_reason": finish_reason,
                "message": {"role": "assistant", "content": content},
            }
        ]
    }


def _decision_content(**overrides: Any) -> str:
    payload: dict[str, Any] = {
        "needs_clarification": False,
        "clarification_reason": None,
        "requires_human_approval": False,
        "human_approval_reason": None,
        "tool_calls": [
            {"name": "list_formations", "arguments": {"etablissement": "IIT"}}
        ],
        "final_answer_hint": None,
    }
    payload.update(overrides)
    return json.dumps(payload)


def _capture(monkeypatch: Any, payload: dict[str, Any]) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def fake_post(url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: int) -> FakeResponse:
        captured.update({"url": url, "headers": headers, "payload": json, "timeout": timeout})
        return FakeResponse(payload)

    monkeypatch.setattr(llm_provider.httpx, "post", fake_post)
    return captured


# --- Schéma strict ---


def test_schema_mirrors_agent_decision_constraints() -> None:
    schema = agent_decision_schema()
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["properties"]) == set(AgentDecision.model_fields)
    assert set(schema["required"]) == set(AgentDecision.model_fields)

    hint = schema["properties"]["final_answer_hint"]["anyOf"][0]
    assert hint["maxLength"] == AGENT_TEXT_MAX_LENGTH

    calls = schema["properties"]["tool_calls"]
    assert calls["maxItems"] == 5
    assert calls["items"]["additionalProperties"] is False
    assert calls["items"]["properties"]["name"]["pattern"] == "^[a-z][a-z0-9_]*$"
    assert calls["items"]["properties"]["arguments"]["type"] == "object"


# --- Réponse JSON valide ---


def test_valid_json_decision_is_returned(monkeypatch: Any) -> None:
    captured = _capture(monkeypatch, _completion(_decision_content()))
    decision = LlamaCppProvider().generate_agent_decision("prompt de test")

    assert isinstance(decision, AgentDecision)
    assert decision.tool_calls[0].name == "list_formations"
    assert decision.tool_calls[0].arguments == {"etablissement": "IIT"}
    assert captured["url"].endswith("/v1/chat/completions")
    assert captured["payload"]["messages"] == [{"role": "user", "content": "prompt de test"}]
    assert "tools" not in captured["payload"]
    assert captured["payload"]["max_tokens"] == AGENT_DECISION_MAX_TOKENS
    response_format = captured["payload"]["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True
    assert response_format["json_schema"]["schema"] == agent_decision_schema()


def test_code_fenced_json_is_accepted(monkeypatch: Any) -> None:
    content = f"```json\n{_decision_content()}\n```"
    _capture(monkeypatch, _completion(content))
    decision = LlamaCppProvider().generate_agent_decision("prompt")
    assert decision.tool_calls[0].name == "list_formations"


# --- Validité de la décision ---


def test_invalid_json_is_rejected(monkeypatch: Any) -> None:
    _capture(monkeypatch, _completion("ceci n'est pas du JSON"))
    with pytest.raises(APIError) as exc:
        LlamaCppProvider().generate_agent_decision("prompt")
    assert exc.value.error_code == "AGENT_DECISION_INVALID"
    assert exc.value.status_code == 502


def test_empty_response_is_rejected(monkeypatch: Any) -> None:
    _capture(monkeypatch, _completion("   "))
    with pytest.raises(APIError) as exc:
        LlamaCppProvider().generate_agent_decision("prompt")
    assert exc.value.error_code == "AGENT_DECISION_INVALID"


def test_truncated_response_is_rejected(monkeypatch: Any) -> None:
    _capture(monkeypatch, _completion('{"tool_calls":[', finish_reason="length"))
    with pytest.raises(APIError) as exc:
        LlamaCppProvider().generate_agent_decision("prompt")
    assert exc.value.error_code == "AGENT_DECISION_INVALID"


def test_text_length_is_enforced(monkeypatch: Any) -> None:
    content = _decision_content(final_answer_hint="a" * (AGENT_TEXT_MAX_LENGTH + 1))
    _capture(monkeypatch, _completion(content))
    with pytest.raises(APIError) as exc:
        LlamaCppProvider().generate_agent_decision("prompt")
    assert exc.value.error_code == "AGENT_DECISION_INVALID"


def test_contradictory_decision_is_rejected(monkeypatch: Any) -> None:
    content = _decision_content(needs_clarification=True)
    _capture(monkeypatch, _completion(content))
    with pytest.raises(APIError) as exc:
        LlamaCppProvider().generate_agent_decision("prompt")
    assert exc.value.error_code == "AGENT_DECISION_INVALID"


# --- Arguments métier invalides : jamais exécutés par le provider ---


def test_invalid_business_arguments_are_returned_but_not_executed(monkeypatch: Any) -> None:
    from app.services.tool_registry import tool_registry

    def forbidden_execution(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Le provider ne doit jamais executer un outil.")

    monkeypatch.setattr(tool_registry, "execute", forbidden_execution)
    content = _decision_content(
        tool_calls=[{"name": "list_formations", "arguments": {"q": "", "page": 0}}]
    )
    _capture(monkeypatch, _completion(content))

    decision = LlamaCppProvider().generate_agent_decision("prompt")
    assert decision.tool_calls[0].arguments == {"q": "", "page": 0}


# --- Erreurs réseau et HTTP ---


def test_timeout_is_reported(monkeypatch: Any) -> None:
    def fake_post(*args: Any, **kwargs: Any) -> None:
        raise httpx.TimeoutException("too slow")

    monkeypatch.setattr(llm_provider.httpx, "post", fake_post)
    with pytest.raises(APIError) as exc:
        LlamaCppProvider().generate_agent_decision("prompt")
    assert exc.value.status_code == 503
    assert exc.value.error_code == "AGENT_DECISION_TIMEOUT"


def test_connection_error_is_reported(monkeypatch: Any) -> None:
    def fake_post(*args: Any, **kwargs: Any) -> None:
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(llm_provider.httpx, "post", fake_post)
    with pytest.raises(APIError) as exc:
        LlamaCppProvider().generate_agent_decision("prompt")
    assert exc.value.status_code == 503
    assert exc.value.error_code == "AGENT_DECISION_UPSTREAM_UNAVAILABLE"


@pytest.mark.parametrize(
    ("status_code", "expected_code", "expected_status"),
    [
        (400, "AGENT_DECISION_UPSTREAM_ERROR", 502),
        (500, "AGENT_DECISION_UPSTREAM_UNAVAILABLE", 503),
    ],
)
def test_http_errors_are_reported(
    monkeypatch: Any, status_code: int, expected_code: str, expected_status: int
) -> None:
    def fake_post(url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: int) -> FakeResponse:
        return FakeResponse({}, status_code=status_code)

    monkeypatch.setattr(llm_provider.httpx, "post", fake_post)
    with pytest.raises(APIError) as exc:
        LlamaCppProvider().generate_agent_decision("prompt")
    assert exc.value.error_code == expected_code
    assert exc.value.status_code == expected_status


def test_empty_prompt_is_rejected() -> None:
    with pytest.raises(APIError) as exc:
        LlamaCppProvider().generate_agent_decision("  ")
    assert exc.value.error_code == "AGENT_DECISION_INVALID"


# --- Non-régression de generate() ---


def test_existing_generate_method_is_preserved(monkeypatch: Any) -> None:
    monkeypatch.setattr(settings, "CHATBOT_PROVIDER", "llama_cpp", raising=False)
    monkeypatch.setattr(settings, "COLAB_INFERENCE_URL", None, raising=False)
    captured: dict[str, Any] = {}

    def fake_post(url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: int) -> FakeResponse:
        captured.update(json)
        return FakeResponse(_completion("réponse existante"))

    monkeypatch.setattr(llm_provider.httpx, "post", fake_post)
    messages = [{"role": "user", "content": "bonjour"}]
    result = generate(messages, "bonjour", [], "fr")

    assert result == "réponse existante"
    assert captured["messages"] == messages
    assert "response_format" not in captured
    assert captured["max_tokens"] == settings.LLM_MAX_TOKENS
