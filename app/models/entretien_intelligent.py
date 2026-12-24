"""Modeles SQLAlchemy - Banque de questions, entretien interactif et rapport."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import Boolean, DateTime, Enum as SAEnum, Float, ForeignKey, Integer, JSON, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DifficulteQuestion(str, Enum):
    FACILE = "FACILE"
    MOYEN = "MOYEN"
    DIFFICILE = "DIFFICILE"


class TypeQuestion(str, Enum):
    QCM = "QCM"
    TEXTE = "TEXTE"


class StatutEntretien(str, Enum):
    EN_COURS = "EN_COURS"
    TERMINE = "TERMINE"


class QuestionEntretien(Base):
    """Question de la banque, adaptée à un parcours (ou commune) et à une compétence."""

    __tablename__ = "questions_entretien"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    parcours_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("parcours.id", ondelete="CASCADE"), nullable=True, index=True
    )
    competence: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    difficulte: Mapped[DifficulteQuestion] = mapped_column(
        SAEnum(DifficulteQuestion, name="difficulte_question"), nullable=False, default=DifficulteQuestion.MOYEN
    )
    type_question: Mapped[TypeQuestion] = mapped_column(
        SAEnum(TypeQuestion, name="type_question"), nullable=False, default=TypeQuestion.QCM
    )
    enonce: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    reponse_correcte: Mapped[str] = mapped_column(Text, nullable=False)
    criteres: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<QuestionEntretien id={self.id} competence={self.competence} difficulte={self.difficulte}>"


class SessionEntretien(Base):
    """Déroulement adaptatif d'un test de niveau pour un candidat."""

    __tablename__ = "sessions_entretien"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    candidat_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parcours_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("parcours.id", ondelete="CASCADE"), nullable=False
    )
    candidature_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("candidatures.id", ondelete="SET NULL"), nullable=True
    )
    statut: Mapped[StatutEntretien] = mapped_column(
        SAEnum(StatutEntretien, name="statut_entretien"), nullable=False, default=StatutEntretien.EN_COURS
    )
    difficulte_courante: Mapped[DifficulteQuestion] = mapped_column(
        SAEnum(DifficulteQuestion, name="difficulte_question"),
        nullable=False,
        default=DifficulteQuestion.MOYEN,
    )
    question_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    reponses: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    score_global: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    niveau_resultat: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    rapport: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    date_debut: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    date_fin: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SessionEntretien id={self.id} statut={self.statut}>"
