"""Modeles SQLAlchemy - Modalites de paiement et echeances/tranches."""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.publication import PublicationStatut


class ModalitePaiement(Base):
    """Modalite de paiement pour une formation / des frais de scolarite."""

    __tablename__ = "modalites_paiement"
    __table_args__ = (
        CheckConstraint(
            "statut IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')",
            name="ck_modalites_paiement_statut",
        ),
        CheckConstraint("nombre_tranches >= 1", name="ck_modalites_paiement_nombre_tranches"),
        CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from",
            name="ck_modalites_paiement_valid_period",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    formation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("parcours.id", ondelete="CASCADE"), nullable=False, index=True
    )
    frais_scolarite_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("frais_scolarite.id", ondelete="CASCADE"), nullable=True, index=True
    )
    type_paiement: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    nombre_tranches: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    statut: Mapped[PublicationStatut] = mapped_column(
        SAEnum(PublicationStatut, name="publication_statut", native_enum=False),
        nullable=False,
        default=PublicationStatut.DRAFT,
        index=True,
    )
    valid_from: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    formation: Mapped["Parcours"] = relationship("Parcours")
    frais_scolarite: Mapped[Optional["FraisScolarite"]] = relationship(back_populates="modalites_paiement")
    published_by: Mapped[Optional["User"]] = relationship("User", foreign_keys=[published_by_id])
    echeances: Mapped[list["ModalitePaiementEcheance"]] = relationship(
        back_populates="modalite", cascade="all, delete-orphan", order_by="ModalitePaiementEcheance.numero"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ModalitePaiement id={self.id} type={self.type_paiement}>"


class ModalitePaiementEcheance(Base):
    """Echeance/tranche d'une modalite de paiement."""

    __tablename__ = "modalites_paiement_echeances"
    __table_args__ = (
        CheckConstraint("numero >= 1", name="ck_modalites_paiement_echeances_numero"),
        CheckConstraint(
            "montant IS NULL OR montant >= 0",
            name="ck_modalites_paiement_echeances_montant",
        ),
        CheckConstraint(
            "pourcentage IS NULL OR (pourcentage >= 0 AND pourcentage <= 100)",
            name="ck_modalites_paiement_echeances_pourcentage",
        ),
        UniqueConstraint(
            "modalite_id",
            "numero",
            name="uq_modalites_paiement_echeances_modalite_numero",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    modalite_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("modalites_paiement.id", ondelete="CASCADE"), nullable=False, index=True
    )
    numero: Mapped[int] = mapped_column(Integer, nullable=False)
    montant: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pourcentage: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    date_limite: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    modalite: Mapped["ModalitePaiement"] = relationship(back_populates="echeances")
