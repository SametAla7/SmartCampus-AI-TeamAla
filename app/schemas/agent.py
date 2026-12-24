"""Schemas Pydantic - Agent guidé (préinscription et réservation)."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.agent_session import AgentSessionStatut


class AgentSessionCreate(BaseModel):
    conversation_id: Optional[UUID] = None
    # Permet de rattacher l'agent à une candidature existante pour réserver un rendez-vous uniquement
    candidature_id: Optional[UUID] = None


class AgentFieldUpdate(BaseModel):
    champ: str = Field(..., min_length=1, max_length=60)
    valeur: str = Field(..., min_length=1, max_length=1000)


class AgentMessageCreate(BaseModel):
    contenu: str = Field(..., min_length=1, max_length=3000)


class AgentConfirmation(BaseModel):
    confirmer: bool


class AgentSessionRead(BaseModel):
    id: UUID
    candidat_id: UUID
    conversation_id: Optional[UUID] = None
    candidature_id: Optional[UUID] = None
    entretien_id: Optional[UUID] = None
    statut: AgentSessionStatut
    mode: str
    donnees: dict
    question_courante: str
    recapitulatif: Optional[str] = None
    champs_manquants: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class AgentTurnResponse(BaseModel):
    session: AgentSessionRead
    reponse: str
