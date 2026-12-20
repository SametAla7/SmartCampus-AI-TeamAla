"""Schemas Pydantic - Specialite."""

from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SpecialiteCreate(BaseModel):
    nom: str = Field(..., min_length=2, max_length=150)
    code: Optional[str] = Field(default=None, max_length=50)
    description: Optional[str] = None
    formation_id: UUID


class SpecialiteUpdate(BaseModel):
    nom: Optional[str] = Field(default=None, min_length=2, max_length=150)
    code: Optional[str] = Field(default=None, max_length=50)
    description: Optional[str] = None
    formation_id: Optional[UUID] = None


class SpecialiteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    nom: str
    code: Optional[str] = None
    description: Optional[str] = None
    formation_id: UUID


class SpecialiteListResponse(BaseModel):
    items: list[SpecialiteRead]
    total: int
    page: int
    limit: int
