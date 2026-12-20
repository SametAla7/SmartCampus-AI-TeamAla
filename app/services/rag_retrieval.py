"""Query embeddings and similarity retrieval from the existing PostgreSQL RAG table.

Adapted for the current houssem/0001 schema:
- keeps legacy active rag_chunks rows (document_version_id IS NULL)
- for versioned rows, enforces current DISPONIBLE version of an ACTIF document
- does NOT rely on Ali's catalogue columns (statut_publication etc.) which are not in 0001
"""

import logging
import math
import re
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import service_unavailable

logger = logging.getLogger(__name__)
EMBEDDING_DIMENSIONS = 768  # verified from the live rag_chunks.embedding column
_SPECIALIZATION_LIST_TERMS = re.compile(
    r"\b(speciali[sz]ations?|specialties|tracks)\b|"
    r"sp\u00e9cialit\u00e9s?|\u0627\u0644\u0627\u062e\u062a\u0635\u0627\u0635\u0627\u062a|\u0627\u062e\u062a\u0635\u0627\u0635\u0627\u062a",
    re.IGNORECASE,
)
_INSTITUTION_COMPARISON_TERMS = re.compile(
    r"\b(compare|comparison|difference|differentiate)\b|"
    r"diff\u00e9rence|comparer|\u0627\u0644\u0641\u0631\u0642|\u0645\u0642\u0627\u0631\u0646\u0629",
    re.IGNORECASE,
)
_AFTER_BAC_TERMS = re.compile(
    r"\b(after|possible|pathways?|programs?|parcours|fili\u00e8res?)\b|"
    r"\u0628\u0639\u062f|\u0628\u0639\u062f\s+\u0627\u0644\u0628\u0627\u0643|\u0627\u0644\u0645\u0633\u0627\u0631\u0627\u062a",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def _load_embedding_model():
    """Load the same local SentenceTransformer encoder used by vectorize_json.py."""
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(
        settings.RAG_EMBEDDING_MODEL,
        revision=settings.RAG_EMBEDDING_REVISION,
        device="cpu",
        cache_folder=settings.RAG_EMBEDDING_CACHE_DIR,
    )


def _query_embedding(question: str) -> list[float]:
    try:
        encoded = _load_embedding_model().encode(question, normalize_embeddings=True)
        values = [float(value) for value in encoded.tolist()]
        if len(values) != EMBEDDING_DIMENSIONS or not all(math.isfinite(value) for value in values):
            raise ValueError(f"Expected {EMBEDDING_DIMENSIONS} finite values")
        return values
    except ValueError as exc:
        logger.warning("The configured encoder returned a vector outside the expected schema")
        raise service_unavailable(
            "RAG_EMBEDDING_INVALID",
            "Le modèle local a retourné un vecteur incompatible avec le schéma documentaire.",
        ) from exc
    except Exception as exc:
        logger.exception("Could not create a query embedding with the configured model")
        raise service_unavailable(
            "RAG_EMBEDDING_UNAVAILABLE",
            "Impossible de charger le modele local de recherche documentaire.",
        ) from exc


def embed_texts(texts: list[str], batch_size: int = 16) -> list[list[float]]:
    """Embed document chunks with the same pinned, normalized encoder as chat queries."""
    if not texts:
        return []
    try:
        encoded = _load_embedding_model().encode(texts, batch_size=batch_size, normalize_embeddings=True)
        vectors = encoded.tolist()
        if len(vectors) != len(texts):
            raise ValueError("The encoder returned a different number of vectors than input texts")
        normalized = [[float(value) for value in vector] for vector in vectors]
        if any(
            len(vector) != EMBEDDING_DIMENSIONS or not all(math.isfinite(value) for value in vector)
            for vector in normalized
        ):
            raise ValueError(f"Expected {EMBEDDING_DIMENSIONS} finite values for every vector")
        return normalized
    except ValueError:
        raise
    except Exception as exc:
        logger.exception("Could not embed document chunks")
        raise service_unavailable(
            "RAG_EMBEDDING_UNAVAILABLE",
            "Impossible de charger le modele local pour indexer ce document.",
        ) from exc


# Compatible with schema 0001 (houssem): legacy chunks have no document_version_id.
# Versioned chunks are allowed only when the linked version/document is current and active.
_PUBLISHED_DOCUMENT_FILTER = """
AND (
    rag_chunks.document_version_id IS NULL
    OR EXISTS (
        SELECT 1
        FROM document_versions AS dv
        JOIN documents AS d ON d.id = dv.document_id
        WHERE dv.id = rag_chunks.document_version_id
          AND dv.statut = 'DISPONIBLE'
          AND d.statut = 'ACTIF'
          AND d.version_courante = dv.numero
    )
)
"""


def retrieve_relevant_chunks(db: Session, question: str) -> list[dict]:
    """Use pgvector cosine search over active rag_chunks (0001-compatible)."""
    embedding = _query_embedding(question)
    vector = "[" + ",".join(repr(value) for value in embedding) + "]"
    folded_question = question.casefold()
    mentions_iit = bool(re.search(r"\biit\b", folded_question))
    mentions_isb = bool(re.search(r"\bisb\b", folded_question))
    institution_filter = "IIT" if mentions_iit and not mentions_isb else "ISB" if mentions_isb and not mentions_iit else None
    params = {
        "query_embedding": vector,
        "min_similarity": settings.RAG_MIN_SIMILARITY,
        "top_k": max(1, min(settings.RAG_TOP_K, 20)),
    }
    institution_clause = (
        "AND institution ILIKE '%IIT%'" if institution_filter == "IIT"
        else "AND institution = 'ISB'" if institution_filter == "ISB"
        else ""
    )
    semantic_result = db.execute(
        text(
            f"""SELECT content, institution, source_file, chunk_type,
                      1 - (embedding <=> CAST(:query_embedding AS vector)) AS similarity
               FROM rag_chunks
               WHERE statut = 'ACTIVE'
                 {_PUBLISHED_DOCUMENT_FILTER}
                 AND 1 - (embedding <=> CAST(:query_embedding AS vector)) >= :min_similarity
                 {institution_clause}
               ORDER BY embedding <=> CAST(:query_embedding AS vector)
               LIMIT :top_k"""
        ),
        params,
    )
    semantic_chunks = [dict(row) for row in semantic_result.mappings().all()]

    list_chunks = []
    if _SPECIALIZATION_LIST_TERMS.search(question):
        list_institution_clause = (
            "AND institution ILIKE '%IIT%'" if institution_filter == "IIT"
            else "AND institution = 'ISB'" if institution_filter == "ISB"
            else ""
        )
        list_result = db.execute(
            text(
                f"""SELECT content, institution, source_file, chunk_type,
                          1 - (embedding <=> CAST(:query_embedding AS vector)) AS similarity
                   FROM rag_chunks
                   WHERE statut = 'ACTIVE'
                     {_PUBLISHED_DOCUMENT_FILTER}
                     AND chunk_type IN ('specialization', 'specializations')
                     {list_institution_clause}
                   ORDER BY institution, content
                   LIMIT :top_k"""
            ),
            {**params, "top_k": max(params["top_k"], 10)},
        )
        list_chunks = [dict(row) for row in list_result.mappings().all()]

    institution_chunks = []
    if _INSTITUTION_COMPARISON_TERMS.search(question) and mentions_iit and mentions_isb:
        institution_result = db.execute(
            text(
                f"""SELECT content, institution, source_file, chunk_type,
                          1 - (embedding <=> CAST(:query_embedding AS vector)) AS similarity
                   FROM rag_chunks
                   WHERE statut = 'ACTIVE' AND chunk_type = 'institution'
                     {_PUBLISHED_DOCUMENT_FILTER}
                   ORDER BY institution
                   LIMIT 10"""
            ),
            params,
        )
        institution_chunks = [dict(row) for row in institution_result.mappings().all()]

    bac_path_chunks = []
    if _AFTER_BAC_TERMS.search(question) and re.search(
        r"\b(bac|baccalaureate|baccalaur\u00e9at)\b|\u0627\u0644\u0628\u0627\u0643|\u0628\u0643\u0627\u0644\u0648\u0631\u064a\u0627",
        question,
        re.IGNORECASE,
    ):
        bac_path_institution_clause = (
            "AND institution ILIKE '%IIT%'" if institution_filter == "IIT"
            else "AND institution = 'ISB'" if institution_filter == "ISB"
            else ""
        )
        bac_path_result = db.execute(
            text(
                f"""SELECT content, institution, source_file, chunk_type,
                          1 - (embedding <=> CAST(:query_embedding AS vector)) AS similarity
                   FROM rag_chunks
                   WHERE statut = 'ACTIVE' AND chunk_type = 'formation'
                     {_PUBLISHED_DOCUMENT_FILTER}
                     AND (content ILIKE '%bac%' OR content ILIKE '%baccalaur%')
                     {bac_path_institution_clause}
                   ORDER BY embedding <=> CAST(:query_embedding AS vector)
                   LIMIT 20"""
            ),
            params,
        )
        bac_path_chunks = [dict(row) for row in bac_path_result.mappings().all()]

    # Acronyms often carry more meaning than their embedding score: supplement
    # vector hits with exact IIT specialization codes when present (master).
    exact_codes = sorted({code for code in ("GLID", "SDIA") if re.search(rf"\b{code}\b", question, re.IGNORECASE)})
    lexical_chunks = []
    if exact_codes:
        keyword_bindings = {f"code_{index}": f"%{code}%" for index, code in enumerate(exact_codes)}
        code_predicates = " OR ".join(f"content ILIKE :code_{index}" for index in range(len(exact_codes)))
        lexical_result = db.execute(
            text(
                f"""SELECT content, institution, source_file, chunk_type,
                          1 - (embedding <=> CAST(:query_embedding AS vector)) AS similarity
                   FROM rag_chunks
                   WHERE statut = 'ACTIVE'
                     {_PUBLISHED_DOCUMENT_FILTER}
                     AND ({code_predicates})
                     {institution_clause}
                   ORDER BY embedding <=> CAST(:query_embedding AS vector)
                   LIMIT :top_k"""
            ),
            {**params, **keyword_bindings},
        )
        lexical_chunks = [dict(row) for row in lexical_result.mappings().all()]

    # List questions need the complete set of existing specialization records;
    # pure nearest-neighbour search can otherwise omit valid tracks (master).
    merged_by_content = {}
    result_limit = max(params["top_k"], 20) if bac_path_chunks else params["top_k"]
    for chunk in [*institution_chunks, *list_chunks, *bac_path_chunks, *lexical_chunks, *semantic_chunks]:
        content = chunk.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        normalized_content = re.sub(r"\s+", " ", content).strip().casefold()
        current = merged_by_content.get(normalized_content)
        if current is None or (chunk.get("similarity") or 0) > (current.get("similarity") or 0):
            merged_by_content[normalized_content] = chunk

    return sorted(
        merged_by_content.values(),
        key=lambda chunk: chunk.get("similarity") or 0,
        reverse=True,
    )[:result_limit]
