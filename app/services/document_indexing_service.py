"""Idempotent worker for document extraction, chunking and PostgreSQL pgvector sync."""

import hashlib
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.document import Document, DocumentStatut
from app.models.document_pipeline import (
    DocumentSyncJob,
    DocumentSyncOperation,
    DocumentSyncStatut,
    DocumentVersion,
)
from app.services.document_chunking import TextChunk, chunk_sections
from app.services.document_extraction import DocumentExtractionError, extract_document
from app.services.rag_retrieval import embed_texts

logger = logging.getLogger(__name__)


def _job_success(job: DocumentSyncJob) -> None:
    now = datetime.now(timezone.utc)
    job.statut = DocumentSyncStatut.SUCCESS
    job.derniere_erreur = None
    job.date_fin = now
    job.date_heartbeat = now


def _delete_document_chunks(db: Session, document_id: uuid.UUID) -> None:
    db.execute(
        text(
            """DELETE FROM rag_chunks
               WHERE document_version_id IN (
                   SELECT id FROM document_versions WHERE document_id = :document_id
               )"""
        ),
        {"document_id": document_id},
    )


def _chunk_metadata(document: Document, version: DocumentVersion, chunk: TextChunk) -> dict:
    return {
        "document_id": str(document.id),
        "document_version_id": str(version.id),
        "version": version.numero,
        "title": document.titre or document.nom,
        "category": document.categorie,
        "institution": document.institution,
        "formation_id": str(document.parcours_id) if document.parcours_id else None,
        "section": chunk.section,
        "original_filename": version.nom_original,
    }


def _chunk_identifier(version_id: uuid.UUID, index: int, content: str) -> str:
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return str(uuid.uuid5(version_id, f"{index}:{digest}"))


def _insert_chunks(
    db: Session,
    job: DocumentSyncJob,
    document: Document,
    version: DocumentVersion,
    chunks: list[TextChunk],
    embeddings: list[list[float]],
    status: str,
) -> None:
    for chunk, vector in zip(chunks, embeddings, strict=True):
        metadata = json.dumps(_chunk_metadata(document, version, chunk), ensure_ascii=False)
        vector_text = "[" + ",".join(repr(value) for value in vector) + "]"
        db.execute(
            text(
                """INSERT INTO rag_chunks
                   (chunk_id, source_file, institution, entity_id, chunk_type, content, metadata,
                    embedding, document_version_id, sync_job_id, statut, created_at, updated_at)
                   VALUES (:chunk_id, :source_file, :institution, :entity_id, 'knowledge_document',
                    :content, CAST(:metadata AS jsonb), CAST(:embedding AS vector),
                    :document_version_id, :sync_job_id, CAST(:statut AS rag_chunk_statut), now(), now())"""
            ),
            {
                "chunk_id": _chunk_identifier(version.id, chunk.index, chunk.content),
                "source_file": version.nom_original,
                "institution": document.institution,
                "entity_id": str(document.id),
                "content": chunk.content,
                "metadata": metadata,
                "embedding": vector_text,
                "document_version_id": version.id,
                "sync_job_id": job.id,
                "statut": status,
            },
        )


def _claim_next_job(db: Session) -> uuid.UUID | None:
    now = datetime.now(timezone.utc)
    stale_before = now - timedelta(minutes=max(int(settings.DOCUMENT_SYNC_STALE_MINUTES), 1))
    stale_jobs = db.query(DocumentSyncJob).filter(
        DocumentSyncJob.statut == DocumentSyncStatut.RUNNING,
        DocumentSyncJob.date_heartbeat < stale_before,
    ).all()
    for stale in stale_jobs:
        stale.statut = DocumentSyncStatut.FAILED if stale.tentatives >= stale.max_tentatives else DocumentSyncStatut.PENDING
        stale.derniere_erreur = stale.derniere_erreur or "Worker interrompu avant la fin du traitement."
        stale.date_fin = now if stale.statut == DocumentSyncStatut.FAILED else None

    job = (
        db.query(DocumentSyncJob)
        .filter(
            DocumentSyncJob.statut == DocumentSyncStatut.PENDING,
            DocumentSyncJob.tentatives < DocumentSyncJob.max_tentatives,
        )
        .order_by(DocumentSyncJob.date_creation.asc())
        .with_for_update(skip_locked=True)
        .first()
    )
    if job is None:
        db.commit()
        return None
    job.statut = DocumentSyncStatut.RUNNING
    job.tentatives += 1
    job.date_debut = job.date_debut or now
    job.date_fin = None
    job.date_heartbeat = now
    db.commit()
    return job.id


def _process_document_job(db: Session, job_id: uuid.UUID) -> None:
    job = db.get(DocumentSyncJob, job_id)
    if job is None:
        return
    version = db.get(DocumentVersion, job.document_version_id) if job.document_version_id else None
    document = db.get(Document, job.document_id) if job.document_id else (db.get(Document, version.document_id) if version else None)
    if document is None or document.candidature_id is not None:
        _job_success(job)
        db.commit()
        return

    if job.operation == DocumentSyncOperation.DELETE or document.statut == DocumentStatut.SUPPRIME:
        _delete_document_chunks(db, document.id)
        _job_success(job)
        db.commit()
        return

    if version is None:
        version = db.query(DocumentVersion).filter(
            DocumentVersion.document_id == document.id,
            DocumentVersion.numero == document.version_courante,
        ).first()
    if version is None:
        raise DocumentExtractionError("Le document ne possede pas de version de fichier.")

    existing_count = db.execute(
        text("SELECT count(*) FROM rag_chunks WHERE document_version_id = :version_id"),
        {"version_id": version.id},
    ).scalar_one()
    if existing_count and version.etat_extraction in {"COMPLETE", "INCOMPLETE"}:
        db.rollback()
        _finalize_existing_chunks(db, job_id, document.id, version.id)
        return

    file_path = settings.DOCUMENT_STORAGE_PATH
    from pathlib import Path

    source = Path(file_path) / version.storage_key
    if not source.is_file():
        raise DocumentExtractionError("Le fichier versionne est absent du stockage configure.")
    extraction = extract_document(source, version.type_mime, version.nom_original)
    chunks = chunk_sections(extraction.sections)
    if not chunks:
        raise DocumentExtractionError("Aucun passage de texte coherent n'a pu etre cree.")
    embeddings = embed_texts([chunk.content for chunk in chunks])

    # Close the read transaction during CPU-heavy work, then reload current publication
    # metadata so a concurrent edit or retirement cannot publish stale material.
    db.rollback()
    job = db.get(DocumentSyncJob, job_id)
    document = db.query(Document).filter(Document.id == document.id).populate_existing().first()
    version = db.query(DocumentVersion).filter(DocumentVersion.id == version.id).populate_existing().first()
    if job is None or document is None or version is None:
        return
    if document.statut == DocumentStatut.SUPPRIME or document.statut_publication == "RETIRE":
        _delete_document_chunks(db, document.id)
        _job_success(job)
        db.commit()
        return

    is_published_current = (
        document.statut == DocumentStatut.ACTIF
        and document.statut_publication == "PUBLIE"
        and document.version_courante == version.numero
    )
    target_status = "ACTIVE" if is_published_current else "STALE"
    if is_published_current:
        db.execute(
            text("UPDATE rag_chunks SET statut = CAST('STALE' AS rag_chunk_statut), updated_at = now() WHERE entity_id = :document_id AND document_version_id IS NULL AND statut = CAST('ACTIVE' AS rag_chunk_statut)"),
            {"document_id": document.id},
        )
    db.execute(text("DELETE FROM rag_chunks WHERE document_version_id = :version_id"), {"version_id": version.id})
    if is_published_current:
        db.execute(
            text(
                """DELETE FROM rag_chunks
                   WHERE document_version_id IN (
                       SELECT id FROM document_versions WHERE document_id = :document_id AND id <> :version_id
                   )"""
            ),
            {"document_id": document.id, "version_id": version.id},
        )
    _insert_chunks(db, job, document, version, chunks, embeddings, target_status)
    version.etat_extraction = "COMPLETE" if extraction.complete else "INCOMPLETE"
    version.message_extraction = "\n".join(extraction.warnings)[:4000] if extraction.warnings else None
    _job_success(job)
    db.commit()


def _finalize_existing_chunks(db: Session, job_id: uuid.UUID, document_id: uuid.UUID, version_id: uuid.UUID) -> None:
    job = db.get(DocumentSyncJob, job_id)
    document = db.query(Document).filter(Document.id == document_id).populate_existing().first()
    if job is None or document is None:
        return
    if document.statut == DocumentStatut.SUPPRIME or document.statut_publication == "RETIRE":
        _delete_document_chunks(db, document.id)
    elif document.statut_publication == "PUBLIE" and document.version_courante == db.get(DocumentVersion, version_id).numero:
        db.execute(
            text("UPDATE rag_chunks SET statut = CAST('STALE' AS rag_chunk_statut), updated_at = now() WHERE entity_id = :document_id AND document_version_id IS NULL AND statut = CAST('ACTIVE' AS rag_chunk_statut)"),
            {"document_id": document.id},
        )
        db.execute(
            text(
                """DELETE FROM rag_chunks
                   WHERE document_version_id IN (
                       SELECT id FROM document_versions WHERE document_id = :document_id AND id <> :version_id
                   )"""
            ),
            {"document_id": document.id, "version_id": version_id},
        )
        db.execute(
            text("UPDATE rag_chunks SET statut = CAST('ACTIVE' AS rag_chunk_statut), sync_job_id = :job_id, updated_at = now() WHERE document_version_id = :version_id"),
            {"job_id": job.id, "version_id": version_id},
        )
    else:
        db.execute(
            text("UPDATE rag_chunks SET statut = CAST('STALE' AS rag_chunk_statut), updated_at = now() WHERE document_version_id = :version_id"),
            {"version_id": version_id},
        )
    _job_success(job)
    db.commit()


def process_next_document_sync_job() -> bool:
    """Claim and process one job. Safe to call from multiple backend instances."""
    db: Session = SessionLocal()
    try:
        job_id = _claim_next_job(db)
        if job_id is None:
            return False
        try:
            _process_document_job(db, job_id)
        except DocumentExtractionError as exc:
            db.rollback()
            job = db.get(DocumentSyncJob, job_id)
            if job:
                version = db.get(DocumentVersion, job.document_version_id) if job.document_version_id else None
                if version:
                    version.etat_extraction = "ECHEC"
                    version.message_extraction = str(exc)[:4000]
                job.statut = DocumentSyncStatut.FAILED
                job.derniere_erreur = str(exc)[:4000]
                job.date_fin = datetime.now(timezone.utc)
                db.commit()
            logger.warning("Document sync job %s failed extraction: %s", job_id, exc)
        except Exception as exc:
            db.rollback()
            job = db.get(DocumentSyncJob, job_id)
            if job:
                job.derniere_erreur = f"{type(exc).__name__}: {exc}"[:4000]
                job.date_heartbeat = datetime.now(timezone.utc)
                if job.tentatives >= job.max_tentatives:
                    job.statut = DocumentSyncStatut.FAILED
                    job.date_fin = datetime.now(timezone.utc)
                else:
                    job.statut = DocumentSyncStatut.PENDING
                    job.date_fin = None
                db.commit()
            logger.exception("Document sync job %s failed", job_id)
        return True
    finally:
        db.close()
