"""Service - Administration RAG (reindexation des fichiers du corpus)."""

from app.core.config import settings
from app.core.errors import service_unavailable


def is_rag_configured() -> bool:
    # Backward-compatible: old config shape OR explicit new RAG/LLM opt-in.
    if settings.RAG_CORPUS_DIR and settings.RAG_VECTOR_STORE and settings.RAG_EMBEDDING_PROVIDER:
        return True
    return bool(settings.CHATBOT_ENABLED and (settings.RAG_EMBEDDING_MODEL or "").strip())


def get_rag_status() -> dict:
    return {
        "configured": is_rag_configured(),
        "corpus_dir": settings.RAG_CORPUS_DIR,
        "vector_store": settings.RAG_VECTOR_STORE or "PostgreSQL rag_chunks (pgvector)",
        "embedding_provider": settings.RAG_EMBEDDING_PROVIDER or settings.RAG_EMBEDDING_MODEL,
    }


def reindex() -> dict:
    """The admin reindex endpoint is not the ingestion path for PostgreSQL chunks."""
    if not is_rag_configured():
        raise service_unavailable(
            "RAG_NOT_CONFIGURED",
            "Le systeme RAG n'est pas configure (corpus, stock de vecteurs ou fournisseur d'embeddings manquant).",
        )
    raise service_unavailable(
        "RAG_REINDEX_NOT_IMPLEMENTED",
        "La réindexation n'est pas disponible ici. Les chunks PostgreSQL existants sont utilisés en lecture seule.",
    )
