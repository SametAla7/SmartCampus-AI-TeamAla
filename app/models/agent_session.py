"""Modele SQLAlchemy - Session de l'agent guidé (préinscription / rendez-vous)."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, JSON, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AgentSessionStatut(str, Enum):
    EN_COURS = "EN_COURS"
    EN_ATTENTE_CONFIRMATION = "EN_ATTENTE_CONFIRMATION"
    ENREGISTRE = "ENREGISTRE"
    ANNULE = "ANNULE"


class AgentSession(Base):
    """État persistant d'une conversation guidée par l'agent.

    Aucune candidature ni aucun entretien n'est créé avant la confirmation
    explicite du candidat (transition vers ENREGISTRE).
    """

    __tablename__ = "agent_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    candidat_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    candidature_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("candidatures.id", ondelete="SET NULL"), nullable=True
    )
    entretien_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("entretiens.id", ondelete="SET NULL"), nullable=True
    )
    statut: Mapped[AgentSessionStatut] = mapped_column(
        SAEnum(AgentSessionStatut, name="agent_session_statut"),
        nullable=False,
        default=AgentSessionStatut.EN_COURS,
    )
    donnees: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    question_courante: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    recapitulatif: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    mode: Mapped[str] = mapped_column(String(40), nullable=False, default="PREINSCRIPTION")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AgentSession id={self.id} statut={self.statut}>"
