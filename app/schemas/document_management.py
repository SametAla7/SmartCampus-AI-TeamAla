"""API schemas for institution-managed knowledge documents."""

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeDocumentUpdate(BaseModel):
    titre: Optional[str] = Field(default=None, min_length=1, max_length=255)
    categorie: Optional[str] = Field(default=None, min_length=1, max_length=80)
    institution: Optional[str] = Field(default=None, pattern=r"^(IIT|ISB)$")
    parcours_id: Optional[UUID] = None

    model_config = ConfigDict(extra="forbid")


class KnowledgeDocumentRead(BaseModel):
    id: UUID
    titre: str
    categorie: str
    institution: str
    parcours_id: Optional[UUID]
    nom: str
    type: str
    taille_octets: Optional[int]
    statut_publication: str
    version_courante: int
    date_ajout: datetime
    date_modification: Optional[datetime]
    date_publication: Optional[datetime]
    etat_extraction: Optional[str] = None
    message_extraction: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class DocumentVersionRead(BaseModel):
    id: UUID
    numero: int
    nom_original: str
    type_mime: str
    taille_octets: int
    hash_sha256: str
    statut: str
    etat_extraction: str
    message_extraction: Optional[str]
    cree_par_id: Optional[UUID]
    date_creation: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentSyncJobRead(BaseModel):
    id: UUID
    document_id: Optional[UUID]
    document_version_id: Optional[UUID]
    operation: str
    statut: str
    tentatives: int
    max_tentatives: int
    derniere_erreur: Optional[str]
    date_creation: datetime
    date_debut: Optional[datetime]
    date_fin: Optional[datetime]

    model_config = ConfigDict(from_attributes=True)


class DocumentAuditEventRead(BaseModel):
    id: UUID
    document_id: Optional[UUID]
    document_version_id: Optional[UUID]
    acteur_id: Optional[UUID]
    action: str
    details: dict[str, Any]
    date_creation: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentPublishRequest(BaseModel):
    version_number: Optional[int] = Field(default=None, ge=1)
