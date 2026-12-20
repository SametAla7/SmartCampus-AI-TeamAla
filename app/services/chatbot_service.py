"""Service - Chatbot : combine donnees officielles (DB) et RAG documentaire (chunks).

Compatibilite:
- generate_reply(...) conserve une signature backward-compatible et retourne une str.
- generate_grounded_reply(...) retourne (reply, chunks, no_reliable_source) pour l'API.

Le pipeline agentique (Phase 3.3B) est utilise uniquement lorsque le routage
deterministe identifie une question necessitant des outils metier. Tous les
autres messages conservent le pipeline existant, sans appel supplementaire.

Le principal authentifie (Phase 4.1) est transmis uniquement par la route
FastAPI, jamais infere du texte ni de la decision du modele.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import settings
from app.core.errors import service_unavailable
from app.db.session import Session
from app.models.conversation import Conversation, Message
from app.schemas.agent_security import AgentPrincipal
from app.services import agent_chat, grounding_policy, llm_provider, prompt_builder
from app.services.agent_router import AgentRoute
# Noms exposes au niveau module pour compatibilite avec les monkeypatches
# et les tests du pipeline existant (branche master).
from app.services.grounding_policy import maybe_answer_without_model
from app.services.llm_provider import generate, selected_provider
from app.services.prompt_builder import build_messages
from app.services.rag_retrieval import retrieve_relevant_chunks

logger = logging.getLogger(__name__)

# References d'import : permettent de respecter les monkeypatches des deux
# branches, qu'ils visent l'alias du module ou la fonction du module d'origine.
_ORIGINAL_GROUNDING = grounding_policy.maybe_answer_without_model
_ORIGINAL_SELECTED_PROVIDER = llm_provider.selected_provider
_ORIGINAL_BUILD_MESSAGES = prompt_builder.build_messages
_ORIGINAL_GENERATE = llm_provider.generate


def _grounding_answer(question: str, chunks: list[dict]) -> str | None:
    if maybe_answer_without_model is not _ORIGINAL_GROUNDING:
        return maybe_answer_without_model(question, chunks)
    return grounding_policy.maybe_answer_without_model(question, chunks)


def _selected_provider() -> str:
    if selected_provider is not _ORIGINAL_SELECTED_PROVIDER:
        return selected_provider()
    return llm_provider.selected_provider()


def _build_prompt_messages(*args, **kwargs) -> list[dict[str, str]]:
    if build_messages is not _ORIGINAL_BUILD_MESSAGES:
        return build_messages(*args, **kwargs)
    return prompt_builder.build_messages(*args, **kwargs)


def _call_generate(*args, **kwargs) -> str:
    if generate is not _ORIGINAL_GENERATE:
        return generate(*args, **kwargs)
    return llm_provider.generate(*args, **kwargs)


def is_chatbot_configured() -> bool:
    # Opt-in global (branche master) : sans CHATBOT_ENABLED aucun pipeline n'est actif.
    if not settings.CHATBOT_ENABLED:
        return False
    provider = (settings.CHATBOT_PROVIDER or "").strip().lower()
    if provider in {"llama_cpp", "llama.cpp", "openai_compatible"}:
        return bool((settings.LLM_BASE_URL or "").strip())
    if provider == "colab":
        return bool((settings.COLAB_INFERENCE_URL or "").strip())
    # Backward-compatible auto-detect: explicit Colab URL means configured.
    if (settings.COLAB_INFERENCE_URL or "").strip():
        return True
    # For local LLM, require explicit opt-in to avoid false positives from defaults.
    if settings.CHATBOT_ENABLED and (settings.LLM_BASE_URL or "").strip():
        return True
    return False


def get_chatbot_status() -> dict:
    provider = llm_provider.selected_provider() if hasattr(llm_provider, "selected_provider") else (settings.CHATBOT_PROVIDER or "unknown")
    return {
        "configured": is_chatbot_configured(),
        "provider": provider,
        "rag_enabled": bool(settings.RAG_EMBEDDING_MODEL),
    }


def _history_items(history) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for turn in (history or []):
        if isinstance(turn, dict):
            role = turn.get("role")
            content = turn.get("content")
        else:
            role = "assistant" if getattr(turn, "est_assistant", False) else "user"
            content = getattr(turn, "contenu", None)
        if role in {"user", "assistant"} and isinstance(content, str) and content.strip():
            items.append({"role": role, "content": content.strip()})
    return items


def _retrieve_chunks(question: str, db=None) -> list[dict]:
    if db is None or not settings.RAG_EMBEDDING_MODEL:
        return []
    try:
        # Appel via le nom du module pour rester monkeypatchable (contrat master).
        return retrieve_relevant_chunks(db, question)
    except service_unavailable:
        # RAG indisponible (modele embeddings absent, DB vectorielle non joignable, etc.)
        # -> on continue avec le contexte officiel seul.
        logger.warning("RAG retrieval unavailable; continuing with official context only")
        return []
    except Exception:
        logger.exception("Unexpected RAG retrieval failure; continuing with official context only")
        return []


def _official_context_is_usable(official_context: str | None) -> bool:
    text = (official_context or "").strip()
    if not text:
        return False
    lowered = text.lower()
    # Consider usable if it contains real sections/data beyond absence markers.
    if "donnees officielles smartcampus" in lowered:
        # if every section says unavailable, treat as not usable
        bad_markers = [
            "aucune formation/programme officiel",
            "aucune condition d'admission valide disponible",
            "aucun frais de scolarite valide disponible",
            "aucune modalite de paiement valide disponible",
        ]
        return not all(marker in lowered for marker in bad_markers)
    return True


def _generate_existing_reply(
    conversation: Any = None,
    contenu: str = "",
    history=None,
    official_context: str | None = None,
    language: str | None = None,
    db=None,
    chunks: list[dict] | None = None,
) -> tuple[str, list[dict], bool]:
    """Pipeline historique, extrait sans modification de comportement."""
    history_items = _history_items(history)
    limit = max(1, min(getattr(settings, "LLM_HISTORY_LIMIT", 12), 50))
    recent_history = history_items[-limit:]
    retrieved = _retrieve_chunks(contenu, db=db) if chunks is None else chunks

    # Deterministic guard/fallback from Ali (safe when no model or no evidence)
    if not is_chatbot_configured():
        safe = _grounding_answer(contenu, retrieved)
        if safe:
            return safe, retrieved, not bool(retrieved)
        if _official_context_is_usable(official_context):
            # No LLM configured but we do have official structured data: give a safe minimal answer.
            return (
                "Le service de génération n'est pas configuré, mais des données officielles existent. "
                "Veuillez reformuler votre question plus précisément (formation, frais, conditions, modalités) "
                "ou contacter l'établissement pour confirmation.",
                retrieved,
                False,
            )
        raise service_unavailable(
            "CHATBOT_NOT_CONFIGURED",
            "Le chatbot n'est pas configure (cle fournisseur ou endpoint absent).",
        )

    # Colab (branche master) : le contexte est porte par le client Colab, pas par
    # le prompt local. On conserve l'historique recent borne.
    if _selected_provider() == "colab":
        history_payload = [
            {"role": item["role"], "content": item["content"]} for item in recent_history
        ]
        return _call_generate([], contenu, history_payload, language), retrieved, False

    # Without retrieval database and without official structured context, no
    # grounded answer is possible (branche master).
    if db is None and not (official_context or "").strip():
        raise service_unavailable("RAG_DATABASE_UNAVAILABLE", "La recherche documentaire n'est pas disponible.")

    safe = _grounding_answer(contenu, retrieved)
    # If we have official context, prefer model/combined answer over "no source" only when safe is just unavailable.
    if safe and not _official_context_is_usable(official_context):
        return safe, retrieved, not bool(retrieved)

    messages = _build_prompt_messages(
        contenu, retrieved, recent_history, official_context=official_context or ""
    )
    reply = _call_generate(messages, contenu, recent_history, language)
    no_reliable_source = False
    # Heuristic: mark no_reliable_source when neither chunks nor usable official context
    if not retrieved and not _official_context_is_usable(official_context):
        no_reliable_source = True
    return reply, retrieved, no_reliable_source


def generate_grounded_reply(
    conversation: Any = None,
    contenu: str = "",
    history=None,
    official_context: str | None = None,
    language: str | None = None,
    db=None,
    principal: AgentPrincipal | None = None,
    require_principal: bool = False,
    idempotency_key: str | None = None,
) -> tuple[str, list[dict], bool]:
    """Return (reply, chunks, no_reliable_source), with deterministic agent routing.

    ``principal`` est optionnel pour compatibilité, mais provient exclusivement
    de la route FastAPI lorsqu'il est fourni. ``require_principal`` active le
    chemin protégé : un principal invalide refuse tout outil agentique.
    """
    history_items = _history_items(history)
    limit = max(1, min(getattr(settings, "LLM_HISTORY_LIMIT", 12), 50))
    recent_history = history_items[-limit:]

    # Sans configuration, on conserve exactement le comportement historique.
    if not is_chatbot_configured():
        return _generate_existing_reply(
            conversation=conversation,
            contenu=contenu,
            history=history,
            official_context=official_context,
            language=language,
            db=db,
        )

    route = agent_chat.route(contenu)
    if route is AgentRoute.HUMAN_APPROVAL:
        logger.info("chatbot_route=HUMAN_APPROVAL")
        return agent_chat.human_approval_reply()
    if route is AgentRoute.CLARIFICATION:
        logger.info("chatbot_route=CLARIFICATION")
        return agent_chat.clarification_reply()
    if route is not AgentRoute.AGENT:
        logger.info("chatbot_route=EXISTING")
        return _generate_existing_reply(
            conversation=conversation,
            contenu=contenu,
            history=history,
            official_context=official_context,
            language=language,
            db=db,
        )

    logger.info("chatbot_route=AGENT")
    chunks = _retrieve_chunks(contenu, db=db)

    def existing_reply_fn() -> tuple[str, list[dict], bool]:
        return _generate_existing_reply(
            conversation=conversation,
            contenu=contenu,
            history=history,
            official_context=official_context,
            language=language,
            db=db,
            chunks=chunks,
        )

    return agent_chat.run_agent_reply(
        question=contenu,
        chunks=chunks,
        recent_history=recent_history,
        official_context=official_context,
        language=language,
        db=db,
        existing_reply_fn=existing_reply_fn,
        principal=principal,
        require_principal=require_principal,
        idempotency_key=idempotency_key,
    )


def generate_reply(
    conversation,
    contenu: str,
    history=None,
    official_context: str | None = None,
    language: str | None = None,
    db=None,
    principal: AgentPrincipal | None = None,
    require_principal: bool = False,
    idempotency_key: str | None = None,
) -> str:
    """Backward-compatible string reply."""
    reply, _chunks, _no_reliable_source = generate_grounded_reply(
        conversation=conversation,
        contenu=contenu,
        history=history,
        official_context=official_context,
        language=language,
        db=db,
        principal=principal,
        require_principal=require_principal,
        idempotency_key=idempotency_key,
    )
    return reply
