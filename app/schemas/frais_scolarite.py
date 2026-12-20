"""Schemas Pydantic - Frais de scolarite."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.publication import PublicationStatut


class FraisScolariteCreate(BaseModel):
    formation_id: UUID
    montant: float = Field(..., gt=0)
    devise: str = Field(default="TND", min_length=1, max_length=10)
    annee_universitaire: str = Field(..., min_length=3, max_length=20)
    description: Optional[str] = None
    statut: PublicationStatut = PublicationStatut.DRAFT
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None


class FraisScolariteUpdate(BaseModel):
    formation_id: Optional[UUID] = None
    montant: Optional[float] = Field(default=None, gt=0)
    devise: Optional[str] = Field(default=None, min_length=1, max_length=10)
    annee_universitaire: Optional[str] = Field(default=None, min_length=3, max_length=20)
    description: Optional[str] = None
    statut: Optional[PublicationStatut] = None
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None


class FraisScolariteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    formation_id: UUID
    montant: float
    devise: str
    annee_universitaire: str
    description: Optional[str] = None
    statut: PublicationStatut
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    published_at: Optional[datetime] = None
    published_by_id: Optional[UUID] = None


class FraisScolariteListResponse(BaseModel):
    items: list[FraisScolariteRead]
    total: int
    page: int
    limit: int
