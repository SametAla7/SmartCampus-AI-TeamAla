"""Modeles SQLAlchemy de la plateforme."""

from app.models.candidature import Candidature, CandidatureStatut, DecisionCandidature, DecisionCandidatureDecision, QCM
from app.models.condition_admission import ConditionAdmission
from app.models.conversation import Conversation, Message
from app.models.demande_complement import DemandeComplement, DemandeComplementStatut
from app.models.document import Document, DocumentStatut
# Modeles canoniques (houssem) + journal d'audit du catalogage (master).
from app.models.document_audit_event import DocumentAuditEvent
from app.models.document_pipeline import DocumentSyncOperation, DocumentSyncStatut
from app.models.document_sync_job import DocumentSyncJob, SyncJobStatut, SyncOperation
from app.models.document_version import DocumentVersion, DocumentVersionStatut
from app.models.entretien import Entretien
from app.models.frais_scolarite import FraisScolarite
from app.models.matiere import Matiere
from app.models.modalite_paiement import ModalitePaiement, ModalitePaiementEcheance
from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.programme_pedagogique import ProgrammePedagogique
from app.models.publication import PublicationStatut
from app.models.rag_chunk import RagChunk, RagChunkStatut
from app.models.specialite import Specialite
from app.models.user import User, UserRole

__all__ = [
    "Candidature",
    "CandidatureStatut",
    "DecisionCandidature",
    "DecisionCandidatureDecision",
    "QCM",
    "ConditionAdmission",
    "Conversation",
    "Message",
    "Document",
    "DocumentStatut",
    "DocumentVersion",
    "DocumentVersionStatut",
    "DocumentSyncJob",
    "DocumentSyncOperation",
    "DocumentSyncStatut",
    "DocumentAuditEvent",
    "SyncOperation",
    "SyncJobStatut",
    "RagChunk",
    "RagChunkStatut",
    "Entretien",
    "FraisScolarite",
    "Matiere",
    "ModalitePaiement",
    "ModalitePaiementEcheance",
    "Parcours",
    "ParcoursEtablissement",
    "ProgrammePedagogique",
    "PublicationStatut",
    "Specialite",
    "User",
    "UserRole",
    "DemandeComplement",
    "DemandeComplementStatut",
]
