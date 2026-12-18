"""Schemas Pydantic - Modalites de paiement."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.publication import PublicationStatut


class EcheancePaiementInput(BaseModel):
    numero: int = Field(..., ge=1)
    montant: Optional[float] = Field(default=None, ge=0)
    pourcentage: Optional[float] = Field(default=None, ge=0, le=100)
    date_limite: Optional[datetime] = None
    description: Optional[str] = Field(default=None, max_length=255)


class EcheancePaiementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    numero: int
    montant: Optional[float] = None
    pourcentage: Optional[float] = None
    date_limite: Optional[datetime] = None
    description: Optional[str] = None


class ModalitePaiementCreate(BaseModel):
    formation_id: UUID
    frais_scolarite_id: Optional[UUID] = None
    type_paiement: str = Field(..., min_length=2, max_length=100)
    nombre_tranches: int = Field(default=1, ge=1)
    description: Optional[str] = None
    statut: PublicationStatut = PublicationStatut.DRAFT
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    echeances: list[EcheancePaiementInput] = Field(default_factory=list)


class ModalitePaiementUpdate(BaseModel):
    formation_id: Optional[UUID] = None
    frais_scolarite_id: Optional[UUID] = None
    type_paiement: Optional[str] = Field(default=None, min_length=2, max_length=100)
    nombre_tranches: Optional[int] = Field(default=None, ge=1)
    description: Optional[str] = None
    statut: Optional[PublicationStatut] = None
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    echeances: Optional[list[EcheancePaiementInput]] = None


class ModalitePaiementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    formation_id: UUID
    frais_scolarite_id: Optional[UUID] = None
    type_paiement: str
    nombre_tranches: int
    description: Optional[str] = None
    statut: PublicationStatut
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    published_at: Optional[datetime] = None
    published_by_id: Optional[UUID] = None
    echeances: list[EcheancePaiementRead] = Field(default_factory=list)


class ModalitePaiementListResponse(BaseModel):
    items: list[ModalitePaiementRead]
    total: int
    page: int
    limit: int
