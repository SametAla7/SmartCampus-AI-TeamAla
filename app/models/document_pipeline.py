"""Compatibilite des imports du pipeline documentaire (branche master).

Les classes ORM canoniques restent celles de la branche houssem
(``document_version``, ``document_sync_job``, ``rag_chunk``) : aucun modele
duplique n'est enregistre dans le registry SQLAlchemy. Ce module fournit
uniquement les alias utilises par les services de catalogage et d'indexation.
"""

from app.models.document_audit_event import DocumentAuditEvent
from app.models.document_sync_job import (
    DocumentSyncJob,
    SyncJobStatut as DocumentSyncStatut,
    SyncOperation as DocumentSyncOperation,
)
from app.models.document_version import DocumentVersion, DocumentVersionStatut

__all__ = [
    "DocumentAuditEvent",
    "DocumentSyncJob",
    "DocumentSyncOperation",
    "DocumentSyncStatut",
    "DocumentVersion",
    "DocumentVersionStatut",
]
