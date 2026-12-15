"""Application-level conversation adapter for the Colab inference client."""

from app.core.config import settings
from app.core.errors import service_unavailable
from app.db.session import Session
from app.models.conversation import Conversation, Message
from app.services.llm_provider import generate, selected_provider
from app.services.prompt_builder import build_messages
from app.services.rag_retrieval import retrieve_relevant_chunks
from app.services.grounding_policy import maybe_answer_without_model


def is_chatbot_configured() -> bool:
    provider = selected_provider()
    provider_configured = (
        bool((settings.COLAB_INFERENCE_URL or "").strip())
        if provider == "colab"
        else provider in {"llama_cpp", "llama.cpp", "openai_compatible"} and bool((settings.LLM_BASE_URL or "").strip())
    )
    return bool(settings.CHATBOT_ENABLED and provider_configured)


def generate_reply(
    conversation: Conversation,
    contenu: str,
    history: list[Message] | None = None,
    language: str | None = None,
    db: Session | None = None,
) -> tuple[str, list[dict]]:
    """Retrieve institutional context and delegate generation to the configured provider.

    Returns:
        tuple: (reply_text, list_of_chunks_used)
    """
    if not is_chatbot_configured():
        raise service_unavailable("CHATBOT_NOT_CONFIGURED", "Le service du chatbot n'est pas configuré.")
    if selected_provider() == "colab":
        history_limit = max(settings.COLAB_INFERENCE_HISTORY_LIMIT, 0)
    else:
        history_limit = max(settings.LLM_HISTORY_LIMIT, 0)
    recent_history = (history or [])[-history_limit:] if history_limit else []
    history_payload = [
        {
            "role": "assistant" if message.est_assistant else "user",
            "content": message.contenu,
        }
        for message in recent_history
    ]
    if selected_provider() == "colab":
        return generate([], contenu, history_payload, language), []
    if db is None:
        raise service_unavailable("RAG_DATABASE_UNAVAILABLE", "La recherche documentaire n'est pas disponible.")
    chunks = retrieve_relevant_chunks(db, contenu)
    grounded_answer = maybe_answer_without_model(contenu, chunks)
    if grounded_answer is not None:
        return grounded_answer, chunks
    prompt = build_messages(contenu, chunks, history_payload)
    return generate(prompt, contenu, history_payload, language), chunks
