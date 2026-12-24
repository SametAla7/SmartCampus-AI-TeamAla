"""Modeles SQLAlchemy - Demandes d'equivalence academique."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import DateTime, Enum as SAEnum, Float, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class EquivalenceStatut(str, Enum):
    BROUILLON = "BROUILLON"
    SOUMISE = "SOUMISE"
    PRE_ANALYSEE = "PRE_ANALYSEE"
    EN_ATTENTE_DECISION = "EN_ATTENTE_DECISION"
    ACCEPTEE = "ACCEPTEE"
    REJETEE = "REJETEE"


class CorrespondanceStatut(str, Enum):
    ACCEPTEE = "ACCEPTEE"
    PARTIELLE = "PARTIELLE"
    REFUSEE = "REFUSEE"


class DemandeEquivalence(Base):
    __tablename__ = "demandes_equivalence"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    candidat_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    candidature_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("candidatures.id", ondelete="SET NULL"), nullable=True, index=True)
    parcours_cible_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("parcours.id", ondelete="CASCADE"), nullable=False)
    statut: Mapped[EquivalenceStatut] = mapped_column(SAEnum(EquivalenceStatut, name="equivalence_statut"), nullable=False, default=EquivalenceStatut.BROUILLON)
    etablissement_origine: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    formation_origine: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    score_global: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rapport: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    commentaire_decision: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    date_creation: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    date_analyse: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    matieres: Mapped[list["MatiereEquivalence"]] = relationship(back_populates="demande", cascade="all, delete-orphan")
    correspondances: Mapped[list["CorrespondanceEquivalence"]] = relationship(back_populates="demande", cascade="all, delete-orphan")


class MatiereEquivalence(Base):
    __tablename__ = "matieres_equivalence"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    demande_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("demandes_equivalence.id", ondelete="CASCADE"), nullable=False, index=True)
    nom_matiere: Mapped[str] = mapped_column(String(200), nullable=False)
    note: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    credits: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    heures: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    description: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)

    demande: Mapped[DemandeEquivalence] = relationship(back_populates="matieres")


class CorrespondanceEquivalence(Base):
    __tablename__ = "correspondances_equivalence"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    demande_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("demandes_equivalence.id", ondelete="CASCADE"), nullable=False, index=True)
    matiere_source: Mapped[str] = mapped_column(String(200), nullable=False)
    matiere_cible: Mapped[str] = mapped_column(String(200), nullable=False)
    statut: Mapped[CorrespondanceStatut] = mapped_column(SAEnum(CorrespondanceStatut, name="correspondance_statut"), nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    commentaire: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    demande: Mapped[DemandeEquivalence] = relationship(back_populates="correspondances")
