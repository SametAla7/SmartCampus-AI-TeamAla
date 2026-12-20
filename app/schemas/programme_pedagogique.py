"""Schemas Pydantic - Programme pedagogique."""

from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ProgrammePedagogiqueCreate(BaseModel):
    titre: str = Field(..., min_length=2, max_length=200)
    description: Optional[str] = None
    niveau: Optional[str] = Field(default=None, max_length=100)
    formation_id: UUID
    specialite_id: Optional[UUID] = None


class ProgrammePedagogiqueUpdate(BaseModel):
    titre: Optional[str] = Field(default=None, min_length=2, max_length=200)
    description: Optional[str] = None
    niveau: Optional[str] = Field(default=None, max_length=100)
    formation_id: Optional[UUID] = None
    specialite_id: Optional[UUID] = None


class ProgrammePedagogiqueRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    titre: str
    description: Optional[str] = None
    niveau: Optional[str] = None
    formation_id: UUID
    specialite_id: Optional[UUID] = None


class ProgrammePedagogiqueListResponse(BaseModel):
    items: list[ProgrammePedagogiqueRead]
    total: int
    page: int
    limit: int
