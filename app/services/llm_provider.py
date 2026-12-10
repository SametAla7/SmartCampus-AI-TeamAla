"""LLM provider adapter for local llama.cpp and the legacy Colab API."""

import logging
from typing import Protocol

import httpx

from app.core.config import settings
from app.core.errors import APIError, service_unavailable
from app.services.colab_inference_client import generate_answer as generate_colab_answer

logger = logging.getLogger(__name__)


class LLMProvider(Protocol):
    def generate(self, messages: list[dict[str, str]]) -> str: ...


class LlamaCppProvider:
    """OpenAI-compatible provider backed by llama-server."""

    def generate(self, messages: list[dict[str, str]]) -> str:
        base_url = settings.LLM_BASE_URL.strip().rstrip("/")
        if not base_url:
            raise service_unavailable("CHATBOT_NOT_CONFIGURED", "L'URL du modèle n'est pas configurée.")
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
            raise service_unavailable("CHATBOT_TIMEOUT", "Le modèle met trop de temps à répondre. Veuillez réessayer.") from exc
        except httpx.HTTPStatusError as exc:
            logger.warning("llama.cpp returned HTTP %s", exc.response.status_code)
            if exc.response.status_code >= 500:
                raise service_unavailable("CHATBOT_UPSTREAM_UNAVAILABLE", "Le service du modèle est temporairement indisponible.") from exc
            raise APIError(502, "CHATBOT_UPSTREAM_ERROR", "Le service du modèle a refusé la requête.") from exc
        except httpx.RequestError as exc:
            logger.warning("Could not connect to llama.cpp: %s", type(exc).__name__)
            raise service_unavailable("CHATBOT_UPSTREAM_UNAVAILABLE", "Impossible de joindre le serveur du modèle.") from exc
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            logger.exception("llama.cpp returned an invalid response")
            raise APIError(502, "CHATBOT_INVALID_RESPONSE", "Le service du modèle a retourné une réponse invalide.") from exc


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
            raise service_unavailable("CHATBOT_NOT_CONFIGURED", "Le service Colab du chatbot n'est pas configuré.")
        return generate_colab_answer(user_message, history, language)
    raise service_unavailable("CHATBOT_PROVIDER_UNSUPPORTED", "Le fournisseur du chatbot configuré n'est pas pris en charge.")
