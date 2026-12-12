"""Business rules for responsible-managed institutional knowledge documents."""

import hashlib
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import UploadFile
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import bad_request, conflict, not_found
from app.models.document import Document, DocumentStatut
from app.models.document_pipeline import (
    DocumentAuditEvent,
    DocumentSyncJob,
    DocumentSyncOperation,
    DocumentSyncStatut,
    DocumentVersion,
    DocumentVersionStatut,
)
from app.models.parcours import Parcours
from app.models.user import User

PUBLICATION_DRAFT = "BROUILLON"
PUBLICATION_PUBLISHED = "PUBLIE"
PUBLICATION_RETIRED = "RETIRE"
ACTIVE_JOB_STATUSES = (DocumentSyncStatut.PENDING, DocumentSyncStatut.RUNNING)
PDF_MIME = "application/pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _validated_file(file: UploadFile) -> tuple[str, str, bytes, str]:
    filename = Path(file.filename or "document").name
    extension = Path(filename).suffix.lower()
    if extension not in {".pdf", ".docx"}:
        raise bad_request("INVALID_KNOWLEDGE_DOCUMENT_TYPE", "Seuls les fichiers PDF et DOCX sont acceptes.")
    content = file.file.read(settings.DOCUMENT_MAX_SIZE_MB * 1024 * 1024 + 1) if file.file else b""
    if not content:
        raise bad_request("EMPTY_FILE", "Le fichier est vide.")
    if len(content) > settings.DOCUMENT_MAX_SIZE_MB * 1024 * 1024:
        raise bad_request("DOCUMENT_TOO_LARGE", f"Le fichier depasse la taille maximale de {settings.DOCUMENT_MAX_SIZE_MB} Mo.")
    if extension == ".pdf":
        if b"%PDF-" not in content[:1024]:
            raise bad_request("INVALID_PDF", "Le contenu du fichier ne correspond pas a un PDF valide.")
        mime_type = PDF_MIME
    else:
        if not content.startswith(b"PK\x03\x04"):
            raise bad_request("INVALID_DOCX", "Le contenu du fichier ne correspond pas a un DOCX valide.")
        mime_type = DOCX_MIME
    digest = hashlib.sha256(content).hexdigest()
    return filename, mime_type, content, digest


def _store_file(filename: str, content: bytes) -> str:
    storage_dir = Path(settings.DOCUMENT_STORAGE_PATH)
    storage_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(filename).suffix.lower()
    key = f"{uuid.uuid4().hex}{suffix}"
    destination = storage_dir / key
    temporary = storage_dir / f"{key}.upload"
    try:
        temporary.write_bytes(content)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return key


def _validate_formation(db: Session, institution: str, parcours_id: UUID | None) -> None:
    if institution not in {"IIT", "ISB"}:
        raise bad_request("INVALID_INSTITUTION", "L'institution doit etre IIT ou ISB.")
    if parcours_id is None:
        return
    parcours = db.query(Parcours).filter(Parcours.id == parcours_id).first()
    if parcours is None:
        raise not_found("FORMATION_NOT_FOUND", "La formation associee est introuvable.")
    if parcours.etablissement.value != institution:
        raise bad_request("FORMATION_INSTITUTION_MISMATCH", "La formation selectionnee n'appartient pas a cette institution.")


def _audit(
    db: Session,
    action: str,
    actor_id: UUID | None,
    document: Document | None = None,
    version: DocumentVersion | None = None,
    details: dict[str, Any] | None = None,
) -> DocumentAuditEvent:
    event = DocumentAuditEvent(
        document_id=document.id if document else None,
        document_version_id=version.id if version else None,
        acteur_id=actor_id,
        action=action,
        details=details or {},
    )
    db.add(event)
    return event


def _find_active_job(db: Session, *, document_id: UUID | None = None, version_id: UUID | None = None) -> DocumentSyncJob | None:
    query = db.query(DocumentSyncJob).filter(DocumentSyncJob.statut.in_(ACTIVE_JOB_STATUSES))
    if document_id is not None:
        query = query.filter(DocumentSyncJob.document_id == document_id)
    else:
        query = query.filter(DocumentSyncJob.document_version_id == version_id)
    return query.order_by(DocumentSyncJob.date_creation.desc()).first()


def enqueue_document_sync(
    db: Session,
    operation: DocumentSyncOperation,
    actor_id: UUID | None,
    *,
    document_id: UUID | None = None,
    version_id: UUID | None = None,
) -> DocumentSyncJob:
    """Keep one active job per document/version; each user mutation has its own audit event."""
    if (document_id is None) == (version_id is None):
        raise ValueError("A sync job must target exactly one document or document version")
    existing = _find_active_job(db, document_id=document_id, version_id=version_id)
    if existing:
        if existing.statut == DocumentSyncStatut.PENDING:
            existing.operation = operation
            existing.max_tentatives = max(int(settings.DOCUMENT_SYNC_MAX_ATTEMPTS), 1)
            existing.derniere_erreur = None
        return existing
    job = DocumentSyncJob(
        document_id=document_id,
        document_version_id=version_id,
        operation=operation,
        statut=DocumentSyncStatut.PENDING,
        tentatives=0,
        max_tentatives=max(int(settings.DOCUMENT_SYNC_MAX_ATTEMPTS), 1),
        demande_par_id=actor_id,
    )
    db.add(job)
    return job


def _get_knowledge_document(db: Session, document_id: UUID, *, lock: bool = False) -> Document:
    query = db.query(Document).filter(Document.id == document_id, Document.candidature_id.is_(None))
    if lock:
        query = query.with_for_update()
    document = query.first()
    if document is None:
        raise not_found("KNOWLEDGE_DOCUMENT_NOT_FOUND", "Document institutionnel introuvable.")
    return document


def create_knowledge_document(
    db: Session,
    actor: User,
    file: UploadFile,
    *,
    titre: str,
    categorie: str,
    institution: str,
    parcours_id: UUID | None,
) -> Document:
    filename, mime_type, content, digest = _validated_file(file)
    titre, categorie = titre.strip(), categorie.strip()
    if not titre or not categorie:
        raise bad_request("DOCUMENT_METADATA_REQUIRED", "Le titre et la categorie sont obligatoires.")
    _validate_formation(db, institution, parcours_id)
    storage_key = _store_file(filename, content)
    now = datetime.now(timezone.utc)
    document = Document(
        candidature_id=None,
        nom=filename,
        type=mime_type,
        taille_octets=len(content),
        storage_key=storage_key,
        date_ajout=now,
        statut=DocumentStatut.ACTIF,
        version_courante=1,
        hash_sha256=digest,
        ajoute_par_id=actor.id,
        titre=titre,
        categorie=categorie,
        institution=institution,
        parcours_id=parcours_id,
        statut_publication=PUBLICATION_DRAFT,
    )
    db.add(document)
    try:
        db.flush()
        version = DocumentVersion(
            document_id=document.id,
            numero=1,
            storage_key=storage_key,
            nom_original=filename,
            type_mime=mime_type,
            taille_octets=len(content),
            hash_sha256=digest,
            statut=DocumentVersionStatut.DISPONIBLE,
            cree_par_id=actor.id,
            etat_extraction="EN_ATTENTE",
        )
        db.add(version)
        db.flush()
        _audit(db, "CREATED", actor.id, document, version, {"titre": titre, "categorie": categorie, "institution": institution})
        enqueue_document_sync(db, DocumentSyncOperation.ADD, actor.id, version_id=version.id)
        db.commit()
        db.refresh(document)
        return document
    except Exception:
        db.rollback()
        (Path(settings.DOCUMENT_STORAGE_PATH) / storage_key).unlink(missing_ok=True)
        raise


def list_knowledge_documents(db: Session) -> list[Document]:
    return (
        db.query(Document)
        .filter(Document.candidature_id.is_(None))
        .order_by(Document.date_modification.desc().nullslast(), Document.date_ajout.desc())
        .all()
    )


def get_knowledge_document(db: Session, document_id: UUID) -> Document:
    return _get_knowledge_document(db, document_id)


def update_knowledge_document(db: Session, actor: User, document_id: UUID, changes: dict[str, Any]) -> Document:
    document = _get_knowledge_document(db, document_id, lock=True)
    if document.statut == DocumentStatut.SUPPRIME or document.statut_publication == PUBLICATION_RETIRED:
        raise conflict("DOCUMENT_RETIRED", "Un document retire ne peut plus etre modifie.")
    before = {}
    allowed = {"titre", "categorie", "institution", "parcours_id"}
    unknown = set(changes) - allowed
    if unknown:
        raise bad_request("INVALID_DOCUMENT_FIELDS", "Certains champs de document ne sont pas modifiables.")
    resolved_institution = changes.get("institution", document.institution)
    resolved_formation = changes.get("parcours_id", document.parcours_id)
    _validate_formation(db, resolved_institution, resolved_formation)
    for field, value in changes.items():
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise bad_request("DOCUMENT_METADATA_REQUIRED", f"Le champ {field} ne peut pas etre vide.")
        previous = getattr(document, field)
        if previous != value:
            before[field] = str(previous) if isinstance(previous, UUID) else previous
            setattr(document, field, value)
    if not before:
        return document
    document.date_modification = datetime.now(timezone.utc)
    _audit(db, "METADATA_UPDATED", actor.id, document, details={"before": before, "after": changes})
    enqueue_document_sync(db, DocumentSyncOperation.UPDATE, actor.id, document_id=document.id)
    db.commit()
    db.refresh(document)
    return document


def add_document_version(db: Session, actor: User, document_id: UUID, file: UploadFile) -> DocumentVersion:
    document = _get_knowledge_document(db, document_id, lock=True)
    if document.statut == DocumentStatut.SUPPRIME or document.statut_publication == PUBLICATION_RETIRED:
        raise conflict("DOCUMENT_RETIRED", "Un document retire ne peut pas recevoir de nouvelle version.")
    filename, mime_type, content, digest = _validated_file(file)
    last_number = db.query(func.max(DocumentVersion.numero)).filter(DocumentVersion.document_id == document.id).scalar() or 0
    storage_key = _store_file(filename, content)
    version = DocumentVersion(
        document_id=document.id,
        numero=last_number + 1,
        storage_key=storage_key,
        nom_original=filename,
        type_mime=mime_type,
        taille_octets=len(content),
        hash_sha256=digest,
        statut=DocumentVersionStatut.DISPONIBLE,
        cree_par_id=actor.id,
        etat_extraction="EN_ATTENTE",
    )
    document.date_modification = datetime.now(timezone.utc)
    db.add(version)
    try:
        db.flush()
        _audit(db, "VERSION_UPLOADED", actor.id, document, version, {"numero": version.numero, "sha256": digest})
        enqueue_document_sync(db, DocumentSyncOperation.ADD, actor.id, version_id=version.id)
        db.commit()
        db.refresh(version)
        return version
    except Exception:
        db.rollback()
        (Path(settings.DOCUMENT_STORAGE_PATH) / storage_key).unlink(missing_ok=True)
        raise


def publish_document_version(db: Session, actor: User, document_id: UUID, version_number: int | None = None) -> Document:
    document = _get_knowledge_document(db, document_id, lock=True)
    if document.statut == DocumentStatut.SUPPRIME or document.statut_publication == PUBLICATION_RETIRED:
        raise conflict("DOCUMENT_RETIRED", "Un document retire ne peut pas etre republie.")
    target_number = version_number or int(document.version_courante)
    version = (
        db.query(DocumentVersion)
        .filter(DocumentVersion.document_id == document.id, DocumentVersion.numero == target_number)
        .with_for_update()
        .first()
    )
    if version is None:
        raise not_found("DOCUMENT_VERSION_NOT_FOUND", "La version demandee est introuvable.")
    if version.etat_extraction not in {"COMPLETE", "INCOMPLETE"}:
        raise conflict("DOCUMENT_VERSION_NOT_PROCESSED", "La version doit etre extraite avec succes avant publication.")
    if db.query(DocumentSyncJob.id).filter(
        DocumentSyncJob.document_version_id == version.id,
        DocumentSyncJob.statut.in_(ACTIVE_JOB_STATUSES),
    ).first():
        raise conflict("DOCUMENT_VERSION_INDEXING", "Le traitement d'indexation est encore en cours.")
    has_chunks = db.execute(
        text("SELECT 1 FROM rag_chunks WHERE document_version_id = :version_id LIMIT 1"),
        {"version_id": version.id},
    ).first()
    if not has_chunks:
        raise conflict("DOCUMENT_VERSION_NOT_INDEXED", "Aucun passage indexe n'a ete trouve pour cette version.")
    previous_version = document.version_courante
    document.version_courante = version.numero
    document.statut = DocumentStatut.ACTIF
    document.statut_publication = PUBLICATION_PUBLISHED
    document.date_publication = datetime.now(timezone.utc)
    document.date_modification = document.date_publication
    document.nom = version.nom_original
    document.type = version.type_mime
    document.taille_octets = version.taille_octets
    document.storage_key = version.storage_key
    document.hash_sha256 = version.hash_sha256
    _audit(
        db,
        "PUBLISHED",
        actor.id,
        document,
        version,
        {"ancienne_version": previous_version, "version_publiee": version.numero},
    )
    enqueue_document_sync(db, DocumentSyncOperation.UPDATE, actor.id, document_id=document.id)
    db.commit()
    db.refresh(document)
    return document


def retire_knowledge_document(db: Session, actor: User, document_id: UUID) -> Document:
    document = _get_knowledge_document(db, document_id, lock=True)
    if document.statut_publication == PUBLICATION_RETIRED:
        return document
    document.statut = DocumentStatut.SUPPRIME
    document.statut_publication = PUBLICATION_RETIRED
    document.date_modification = datetime.now(timezone.utc)
    _audit(db, "RETIRED", actor.id, document, details={"version_courante": document.version_courante})
    enqueue_document_sync(db, DocumentSyncOperation.DELETE, actor.id, document_id=document.id)
    db.commit()
    db.refresh(document)
    return document


def list_document_versions(db: Session, document_id: UUID) -> list[DocumentVersion]:
    document = _get_knowledge_document(db, document_id)
    return db.query(DocumentVersion).filter(DocumentVersion.document_id == document.id).order_by(DocumentVersion.numero.desc()).all()


def get_document_version(db: Session, document_id: UUID, version_number: int) -> DocumentVersion:
    _get_knowledge_document(db, document_id)
    version = db.query(DocumentVersion).filter(
        DocumentVersion.document_id == document_id,
        DocumentVersion.numero == version_number,
    ).first()
    if version is None:
        raise not_found("DOCUMENT_VERSION_NOT_FOUND", "La version demandee est introuvable.")
    return version


def list_document_jobs(db: Session, document_id: UUID | None = None) -> list[DocumentSyncJob]:
    query = db.query(DocumentSyncJob)
    if document_id is not None:
        query = query.outerjoin(DocumentVersion, DocumentVersion.id == DocumentSyncJob.document_version_id).filter(
            (DocumentSyncJob.document_id == document_id) | (DocumentVersion.document_id == document_id)
        )
    return query.order_by(DocumentSyncJob.date_creation.desc()).limit(200).all()


def get_document_job(db: Session, job_id: UUID) -> DocumentSyncJob:
    job = db.query(DocumentSyncJob).filter(DocumentSyncJob.id == job_id).first()
    if job is None:
        raise not_found("DOCUMENT_SYNC_JOB_NOT_FOUND", "Traitement documentaire introuvable.")
    return job


def retry_document_job(db: Session, actor: User, job_id: UUID) -> DocumentSyncJob:
    failed = get_document_job(db, job_id)
    if failed.statut != DocumentSyncStatut.FAILED:
        raise conflict("DOCUMENT_SYNC_JOB_NOT_FAILED", "Seul un traitement echoue peut etre relance.")
    if failed.document_version_id is None and failed.document_id is None:
        raise conflict("DOCUMENT_SYNC_JOB_TARGET_MISSING", "Ce traitement n'est plus rattache a un document.")
    target_doc = failed.document_id
    target_version = failed.document_version_id
    version = db.get(DocumentVersion, target_version) if target_version else None
    document = db.get(Document, target_doc) if target_doc else (db.get(Document, version.document_id) if version else None)
    if document is None or document.candidature_id is not None:
        raise conflict("DOCUMENT_SYNC_JOB_TARGET_MISSING", "Le document a relancer est introuvable.")
    if version:
        version.etat_extraction = "EN_ATTENTE"
        version.message_extraction = None
    _audit(db, "RETRY_REQUESTED", actor.id, document, version, {"job_id": str(failed.id)})
    new_job = enqueue_document_sync(
        db,
        failed.operation,
        actor.id,
        document_id=target_doc,
        version_id=target_version,
    )
    db.commit()
    db.refresh(new_job)
    return new_job


def list_document_audit(db: Session, document_id: UUID) -> list[DocumentAuditEvent]:
    _get_knowledge_document(db, document_id)
    return db.query(DocumentAuditEvent).filter(DocumentAuditEvent.document_id == document_id).order_by(DocumentAuditEvent.date_creation.desc()).limit(200).all()


def version_file_path(version: DocumentVersion) -> Path:
    return Path(settings.DOCUMENT_STORAGE_PATH) / version.storage_key


def to_knowledge_document_read(db: Session, document: Document) -> dict[str, Any]:
    version = db.query(DocumentVersion).filter(
        DocumentVersion.document_id == document.id,
        DocumentVersion.numero == document.version_courante,
    ).first()
    return {
        "id": document.id,
        "titre": document.titre or document.nom,
        "categorie": document.categorie or "",
        "institution": document.institution or "",
        "parcours_id": document.parcours_id,
        "nom": document.nom,
        "type": document.type,
        "taille_octets": document.taille_octets,
        "statut_publication": document.statut_publication,
        "version_courante": document.version_courante,
        "date_ajout": document.date_ajout,
        "date_modification": document.date_modification,
        "date_publication": document.date_publication,
        "etat_extraction": version.etat_extraction if version else None,
        "message_extraction": version.message_extraction if version else None,
    }
