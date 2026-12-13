"""Service - Administration RAG (reindexation des fichiers du corpus)."""

from app.core.config import settings
from app.core.errors import service_unavailable


def is_rag_configured() -> bool:
    return bool(settings.RAG_EMBEDDING_MODEL)


def get_rag_status() -> dict:
    return {
        "configured": is_rag_configured(),
        "corpus_dir": None,
        "vector_store": "PostgreSQL rag_chunks (pgvector)",
        "embedding_provider": settings.RAG_EMBEDDING_MODEL,
    }


def reindex() -> dict:
    """The admin reindex endpoint is not the ingestion path for PostgreSQL chunks."""
    raise service_unavailable(
        "RAG_REINDEX_NOT_IMPLEMENTED",
        "La réindexation n'est pas disponible ici. Les chunks PostgreSQL existants sont utilisés en lecture seule.",
    )
