"""Schema Pydantic - Conversation, Message et QCM."""

from datetime import datetime
from uuid import UUID
from typing import Optional

from pydantic import BaseModel, Field


class ConversationCreate(BaseModel):
    pass


class ConversationRead(BaseModel):
    id: UUID
    candidat_id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class MessageCreate(BaseModel):
    contenu: str = Field(..., min_length=1, max_length=5000)


class MessageRead(BaseModel):
    id: UUID
    conversation_id: UUID
    sender_id: UUID | None = None
    contenu: str
    est_assistant: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class DocumentReference(BaseModel):
    """Référence à un document source utilisé pour la réponse."""
    chunk_id: UUID
    document_id: UUID
    document_titre: str
    institution: str | None = None
    chunk_type: str | None = None
    publication: str | None = None
    score: float
    extrait: str  # Premier 300 caractères du chunk


class MessageWithReferencesRead(MessageRead):
    """Message avec les références des documents sources."""
    sources: list[DocumentReference] = Field(default_factory=list)
    no_reliable_source: bool = False  # True si aucun passage fiable n'a été trouvé


class ConversationDetailResponse(BaseModel):
    id: UUID
    candidat_id: UUID
    created_at: datetime
    updated_at: datetime
    messages: list[MessageRead]
