"""Schemas Pydantic - Equivalence."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.equivalence import CorrespondanceStatut, EquivalenceStatut


class MatiereEquivalenceCreate(BaseModel):
    nom_matiere: str = Field(..., min_length=1, max_length=200)
    note: Optional[float] = Field(default=None, ge=0, le=20)
    credits: Optional[float] = Field(default=None, ge=0)
    heures: Optional[int] = Field(default=None, ge=0)
    description: Optional[str] = Field(default=None, max_length=1000)


class MatiereEquivalenceRead(MatiereEquivalenceCreate):
    id: UUID
    demande_id: UUID
    model_config = {"from_attributes": True}


class CorrespondanceEquivalenceRead(BaseModel):
    id: UUID
    matiere_source: str
    matiere_cible: str
    statut: CorrespondanceStatut
    score: float
    commentaire: Optional[str] = None
    model_config = {"from_attributes": True}


class DemandeEquivalenceCreate(BaseModel):
    candidature_id: Optional[UUID] = None
    parcours_cible_id: UUID
    etablissement_origine: Optional[str] = Field(default=None, max_length=255)
    formation_origine: Optional[str] = Field(default=None, max_length=255)
    matieres: list[MatiereEquivalenceCreate] = Field(default_factory=list)


class DemandeEquivalenceRead(BaseModel):
    id: UUID
    candidat_id: UUID
    candidature_id: Optional[UUID] = None
    parcours_cible_id: UUID
    statut: EquivalenceStatut
    etablissement_origine: Optional[str] = None
    formation_origine: Optional[str] = None
    score_global: Optional[float] = None
    rapport: Optional[str] = None
    commentaire_decision: Optional[str] = None
    date_creation: datetime
    date_analyse: Optional[datetime] = None
    matieres: list[MatiereEquivalenceRead] = Field(default_factory=list)
    correspondances: list[CorrespondanceEquivalenceRead] = Field(default_factory=list)
    model_config = {"from_attributes": True}


class EquivalenceDecision(BaseModel):
    accepter: bool
    commentaire: Optional[str] = Field(default=None, max_length=2000)
