"""Schemas Pydantic - Condition d'admission."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.publication import PublicationStatut


class ConditionAdmissionCreate(BaseModel):
    titre: str = Field(..., min_length=2, max_length=200)
    description: Optional[str] = None
    type_condition: Optional[str] = Field(default=None, max_length=100)
    niveau_requis: Optional[str] = Field(default=None, max_length=200)
    documents_demandes: Optional[str] = None
    formation_id: UUID
    statut: PublicationStatut = PublicationStatut.DRAFT
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None


class ConditionAdmissionUpdate(BaseModel):
    titre: Optional[str] = Field(default=None, min_length=2, max_length=200)
    description: Optional[str] = None
    type_condition: Optional[str] = Field(default=None, max_length=100)
    niveau_requis: Optional[str] = Field(default=None, max_length=200)
    documents_demandes: Optional[str] = None
    formation_id: Optional[UUID] = None
    statut: Optional[PublicationStatut] = None
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None


class ConditionAdmissionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    titre: str
    description: Optional[str] = None
    type_condition: Optional[str] = None
    niveau_requis: Optional[str] = None
    documents_demandes: Optional[str] = None
    formation_id: UUID
    statut: PublicationStatut
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    published_at: Optional[datetime] = None
    published_by_id: Optional[UUID] = None


class ConditionAdmissionListResponse(BaseModel):
    items: list[ConditionAdmissionRead]
    total: int
    page: int
    limit: int
