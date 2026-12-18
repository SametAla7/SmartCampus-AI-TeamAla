"""Schemas Pydantic - Matiere."""

from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class MatiereCreate(BaseModel):
    nom: str = Field(..., min_length=2, max_length=200)
    code: Optional[str] = Field(default=None, max_length=50)
    description: Optional[str] = None
    credits: Optional[float] = Field(default=None, ge=0)
    semestre: Optional[int] = Field(default=None, ge=1, le=12)
    programme_id: UUID


class MatiereUpdate(BaseModel):
    nom: Optional[str] = Field(default=None, min_length=2, max_length=200)
    code: Optional[str] = Field(default=None, max_length=50)
    description: Optional[str] = None
    credits: Optional[float] = Field(default=None, ge=0)
    semestre: Optional[int] = Field(default=None, ge=1, le=12)
    programme_id: Optional[UUID] = None


class MatiereRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    nom: str
    code: Optional[str] = None
    description: Optional[str] = None
    credits: Optional[float] = None
    semestre: Optional[int] = None
    programme_id: UUID


class MatiereListResponse(BaseModel):
    items: list[MatiereRead]
    total: int
    page: int
    limit: int
