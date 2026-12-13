"""Routes - Documents."""

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_role
from app.core.errors import not_found
from app.db.session import Session, get_db
from app.models.document import Document
from app.schemas.document import DocumentRead
from app.services.document_service import get_document, get_document_file_path
from app.models.user import UserRole
from app.schemas.document_management import (
    DocumentAuditEventRead, DocumentPublishRequest, DocumentSyncJobRead,
    DocumentVersionRead, KnowledgeDocumentRead, KnowledgeDocumentUpdate,
)
from app.services import document_catalog_service as catalog

router = APIRouter(prefix="/documents", tags=["Documents"])
knowledge_manager = require_role(UserRole.RESPONSABLE, UserRole.ADMINISTRATEUR)


@router.post("/knowledge", response_model=KnowledgeDocumentRead, status_code=201)
def create_knowledge_document_endpoint(
    titre: str = Form(...), categorie: str = Form(...), institution: str = Form(...),
    parcours_id: UUID | None = Form(default=None), file: UploadFile = File(...),
    user=Depends(knowledge_manager), db: Session = Depends(get_db),
):
    document = catalog.create_knowledge_document(
        db, user, file, titre=titre, categorie=categorie, institution=institution, parcours_id=parcours_id
    )
    return catalog.to_knowledge_document_read(db, document)


@router.get("/knowledge", response_model=list[KnowledgeDocumentRead])
def list_knowledge_documents_endpoint(user=Depends(knowledge_manager), db: Session = Depends(get_db)):
    return [catalog.to_knowledge_document_read(db, item) for item in catalog.list_knowledge_documents(db)]


@router.get("/knowledge/{document_id}", response_model=KnowledgeDocumentRead)
def get_knowledge_document_endpoint(document_id: UUID, user=Depends(knowledge_manager), db: Session = Depends(get_db)):
    return catalog.to_knowledge_document_read(db, catalog.get_knowledge_document(db, document_id))


@router.patch("/knowledge/{document_id}", response_model=KnowledgeDocumentRead)
def update_knowledge_document_endpoint(
    document_id: UUID, payload: KnowledgeDocumentUpdate,
    user=Depends(knowledge_manager), db: Session = Depends(get_db),
):
    document = catalog.update_knowledge_document(db, user, document_id, payload.model_dump(exclude_unset=True))
    return catalog.to_knowledge_document_read(db, document)


@router.post("/knowledge/{document_id}/versions", response_model=DocumentVersionRead, status_code=201)
def add_document_version_endpoint(
    document_id: UUID, file: UploadFile = File(...), user=Depends(knowledge_manager), db: Session = Depends(get_db),
):
    return catalog.add_document_version(db, user, document_id, file)


@router.get("/knowledge/{document_id}/versions", response_model=list[DocumentVersionRead])
def list_document_versions_endpoint(document_id: UUID, user=Depends(knowledge_manager), db: Session = Depends(get_db)):
    return catalog.list_document_versions(db, document_id)


@router.get("/knowledge/{document_id}/versions/{version_number}/download")
def download_document_version_endpoint(
    document_id: UUID, version_number: int, user=Depends(knowledge_manager), db: Session = Depends(get_db),
):
    version = catalog.get_document_version(db, document_id, version_number)
    path = catalog.version_file_path(version)
    if not path.is_file():
        raise not_found("DOCUMENT_VERSION_FILE_NOT_FOUND", "Le fichier de cette version est absent du stockage.")
    return FileResponse(path, media_type=version.type_mime, filename=version.nom_original)


@router.post("/knowledge/{document_id}/publish", response_model=KnowledgeDocumentRead)
def publish_document_endpoint(
    document_id: UUID, payload: DocumentPublishRequest,
    user=Depends(knowledge_manager), db: Session = Depends(get_db),
):
    document = catalog.publish_document_version(db, user, document_id, payload.version_number)
    return catalog.to_knowledge_document_read(db, document)


@router.delete("/knowledge/{document_id}", response_model=KnowledgeDocumentRead)
def retire_document_endpoint(document_id: UUID, user=Depends(knowledge_manager), db: Session = Depends(get_db)):
    document = catalog.retire_knowledge_document(db, user, document_id)
    return catalog.to_knowledge_document_read(db, document)


@router.get("/knowledge/{document_id}/audit", response_model=list[DocumentAuditEventRead])
def document_audit_endpoint(document_id: UUID, user=Depends(knowledge_manager), db: Session = Depends(get_db)):
    return catalog.list_document_audit(db, document_id)


@router.get("/sync-jobs", response_model=list[DocumentSyncJobRead])
def list_sync_jobs_endpoint(document_id: UUID | None = None, user=Depends(knowledge_manager), db: Session = Depends(get_db)):
    return catalog.list_document_jobs(db, document_id)


@router.post("/sync-jobs/{job_id}/retry", response_model=DocumentSyncJobRead)
def retry_sync_job_endpoint(job_id: UUID, user=Depends(knowledge_manager), db: Session = Depends(get_db)):
    return catalog.retry_document_job(db, user, job_id)


@router.get("/{document_id}/download", summary="Telechargement controle d'un document")
def download_document_endpoint(document_id: UUID, user=Depends(get_current_user), db: Session = Depends(get_db)) -> FileResponse:
    document = get_document(db, document_id, user)
    path = get_document_file_path(document)
    if not path.exists():
        from app.core.errors import not_found

        raise not_found("DOCUMENT_NOT_FOUND", "Document introuvable dans le stockage.")
    return FileResponse(path, media_type=document.type, filename=document.nom)
