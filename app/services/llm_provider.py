"""LLM provider adapter for local llama.cpp and the legacy Colab API."""

import json
import logging
from typing import Any, Protocol

import httpx
from pydantic import ValidationError

from app.core.config import settings
from app.core.errors import APIError, service_unavailable
from app.schemas.tool_calling import AGENT_TEXT_MAX_LENGTH, AgentDecision
from app.services.colab_inference_client import generate_answer as generate_colab_answer

logger = logging.getLogger(__name__)

# prompt pire cas mesure: 1637 tokens sur une fenetre de 2048.
# 384 laisse une marge de 27 tokens et evite une troncature silencieuse.
AGENT_DECISION_MAX_TOKENS = 384


def agent_decision_schema() -> dict[str, Any]:
    """Schema JSON strict, miroir exact des contraintes de AgentDecision."""
    text = {"anyOf": [{"type": "string", "maxLength": AGENT_TEXT_MAX_LENGTH}, {"type": "null"}]}
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "needs_clarification": {"type": "boolean"},
            "clarification_reason": text,
            "requires_human_approval": {"type": "boolean"},
            "human_approval_reason": text,
            "tool_calls": {
                "type": "array",
                "maxItems": 5,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "name": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 64,
                            "pattern": "^[a-z][a-z0-9_]*$",
                        },
                        "arguments": {"type": "object"},
                    },
                    "required": ["name", "arguments"],
                },
            },
            "final_answer_hint": text,
        },
        "required": [
            "needs_clarification",
            "clarification_reason",
            "requires_human_approval",
            "human_approval_reason",
            "tool_calls",
            "final_answer_hint",
        ],
    }


class LLMProvider(Protocol):
    def generate(self, messages: list[dict[str, str]]) -> str: ...


class LlamaCppProvider:
    """OpenAI-compatible provider backed by llama-server."""

    def generate_agent_decision(self, prompt: str) -> AgentDecision:
        """Obtient une decision structuree via json_schema strict.

        Le provider ne execute aucun outil : il ne fait que produire et valider
        une decision compatible avec AgentDecision. La validation métier des
        arguments reste entierement cote backend.
        """
        base_url = settings.LLM_BASE_URL.strip().rstrip("/")
        if not base_url:
            raise service_unavailable("AGENT_LLM_NOT_CONFIGURED", "L'URL du modele n'est pas configuree.")
        if not isinstance(prompt, str) or not prompt.strip():
            raise APIError(502, "AGENT_DECISION_INVALID", "Le prompt de decision est vide.")

        headers = {}
        if (settings.LLM_API_KEY or "").strip():
            headers["Authorization"] = f"Bearer {settings.LLM_API_KEY.strip()}"

        payload = {
            "model": settings.LLM_MODEL,
            # Template Gemma: role system interdit, un seul message user.
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "agent_decision",
                    "strict": True,
                    "schema": agent_decision_schema(),
                },
            },
            "temperature": settings.LLM_TEMPERATURE,
            "max_tokens": AGENT_DECISION_MAX_TOKENS,
            "stream": False,
        }

        try:
            response = httpx.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=settings.LLM_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            result = response.json()
            choice = result["choices"][0]
            if choice.get("finish_reason") == "length":
                # Une decision tronquee n'est jamais acceptee ni partiellement executee.
                raise ValueError("truncated decision")
            content = choice["message"]["content"]
            if isinstance(content, list):
                content = "".join(
                    part.get("text", "") for part in content if isinstance(part, dict)
                )
            if not isinstance(content, str) or not content.strip():
                raise ValueError("empty assistant content")

            text = content.strip()
            if text.startswith("```"):
                text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            raw = json.loads(text)
            if not isinstance(raw, dict):
                raise ValueError("decision is not an object")
            return AgentDecision.model_validate(raw)
        except httpx.TimeoutException as exc:
            logger.warning("llama.cpp agent decision timed out")
            raise service_unavailable("AGENT_DECISION_TIMEOUT", "Le modele met trop de temps a repondre.") from exc
        except httpx.HTTPStatusError as exc:
            logger.warning("llama.cpp agent decision returned HTTP %s", exc.response.status_code)
            if exc.response.status_code >= 500:
                raise service_unavailable(
                    "AGENT_DECISION_UPSTREAM_UNAVAILABLE", "Le service du modele est temporairement indisponible."
                ) from exc
            raise APIError(502, "AGENT_DECISION_UPSTREAM_ERROR", "Le service du modele a refuse la requete.") from exc
        except httpx.RequestError as exc:
            logger.warning("Could not connect to llama.cpp for agent decision: %s", type(exc).__name__)
            raise service_unavailable(
                "AGENT_DECISION_UPSTREAM_UNAVAILABLE", "Impossible de joindre le serveur du modele."
            ) from exc
        except (ValidationError, ValueError, TypeError, KeyError, IndexError) as exc:
            logger.exception("llama.cpp returned an invalid agent decision")
            raise APIError(502, "AGENT_DECISION_INVALID", "Le modele a retourne une decision invalide.") from exc

    def generate(self, messages: list[dict[str, str]]) -> str:
        base_url = settings.LLM_BASE_URL.strip().rstrip("/")
        if not base_url:
            raise service_unavailable("CHATBOT_NOT_CONFIGURED", "L'URL du mod├¿le n'est pas configur├®e.")
        headers = {}
        if (settings.LLM_API_KEY or "").strip():
            headers["Authorization"] = f"Bearer {settings.LLM_API_KEY.strip()}"
        try:
            response = httpx.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json={
                    "model": settings.LLM_MODEL,
                    "messages": messages,
                    "temperature": settings.LLM_TEMPERATURE,
                    "max_tokens": settings.LLM_MAX_TOKENS,
                    "stream": False,
                },
                timeout=settings.LLM_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            result = response.json()
            answer = result["choices"][0]["message"]["content"]
            if isinstance(answer, list):
                answer = "".join(part.get("text", "") for part in answer if isinstance(part, dict))
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError("empty assistant content")
            return answer.strip()
        except httpx.TimeoutException as exc:
            logger.warning("llama.cpp request timed out")
            raise service_unavailable("CHATBOT_TIMEOUT", "Le mod├¿le met trop de temps ├á r├®pondre. Veuillez r├®essayer.") from exc
        except httpx.HTTPStatusError as exc:
            logger.warning("llama.cpp returned HTTP %s", exc.response.status_code)
            if exc.response.status_code >= 500:
                raise service_unavailable("CHATBOT_UPSTREAM_UNAVAILABLE", "Le service du mod├¿le est temporairement indisponible.") from exc
            raise APIError(502, "CHATBOT_UPSTREAM_ERROR", "Le service du mod├¿le a refus├® la requ├¬te.") from exc
        except httpx.RequestError as exc:
            logger.warning("Could not connect to llama.cpp: %s", type(exc).__name__)
            raise service_unavailable("CHATBOT_UPSTREAM_UNAVAILABLE", "Impossible de joindre le serveur du mod├¿le.") from exc
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            logger.exception("llama.cpp returned an invalid response")
            raise APIError(502, "CHATBOT_INVALID_RESPONSE", "Le service du mod├¿le a retourn├® une r├®ponse invalide.") from exc


def selected_provider() -> str:
    configured = (settings.CHATBOT_PROVIDER or "").strip().lower()
    if configured:
        return configured
    # Keep existing deployments using only COLAB_INFERENCE_URL working.
    return "colab" if (settings.COLAB_INFERENCE_URL or "").strip() else "llama_cpp"


def generate(messages: list[dict[str, str]], user_message: str, history: list[dict[str, str]], language: str | None = None) -> str:
    provider = selected_provider()
    if provider in {"llama_cpp", "llama.cpp", "openai_compatible"}:
        return LlamaCppProvider().generate(messages)
    if provider == "colab":
        if not (settings.COLAB_INFERENCE_URL or "").strip():
            raise service_unavailable("CHATBOT_NOT_CONFIGURED", "Le service Colab du chatbot n'est pas configur├®.")
        return generate_colab_answer(user_message, history, language)
    raise service_unavailable("CHATBOT_PROVIDER_UNSUPPORTED", "Le fournisseur du chatbot configur├® n'est pas pris en charge.")


def generate_agent_decision(prompt: str) -> AgentDecision:
    """Entry point for the orchestrator; never executes a tool."""
    return LlamaCppProvider().generate_agent_decision(prompt)
