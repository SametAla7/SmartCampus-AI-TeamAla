"""Schemas Pydantic - Formation (Parcours academique)."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.parcours import ParcoursEtablissementEnum


class FormationCreate(BaseModel):
    nom: str = Field(..., min_length=2, max_length=150)
    description: Optional[str] = Field(default=None, max_length=1000)
    etablissement: ParcoursEtablissementEnum = ParcoursEtablissementEnum.IIT


class FormationUpdate(BaseModel):
    nom: Optional[str] = Field(default=None, min_length=2, max_length=150)
    description: Optional[str] = Field(default=None, max_length=1000)
    etablissement: Optional[ParcoursEtablissementEnum] = None


class FormationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    nom: str
    description: Optional[str] = None
    etablissement: ParcoursEtablissementEnum
    created_at: datetime


class FormationListResponse(BaseModel):
    items: list[FormationRead]
    total: int
    page: int
    limit: int
