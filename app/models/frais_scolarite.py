"""Modele SQLAlchemy - Frais de scolarite."""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, DateTime, Enum as SAEnum, Float, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.publication import PublicationStatut


class FraisScolarite(Base):
    """Frais de scolarite associes a une formation."""

    __tablename__ = "frais_scolarite"
    __table_args__ = (
        CheckConstraint(
            "statut IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')",
            name="ck_frais_scolarite_statut",
        ),
        CheckConstraint("montant > 0", name="ck_frais_scolarite_montant_positive"),
        CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from",
            name="ck_frais_scolarite_valid_period",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    formation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("parcours.id", ondelete="CASCADE"), nullable=False, index=True
    )
    montant: Mapped[float] = mapped_column(Float, nullable=False)
    devise: Mapped[str] = mapped_column(String(10), nullable=False, default="TND")
    annee_universitaire: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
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
    published_by: Mapped[Optional["User"]] = relationship("User", foreign_keys=[published_by_id])
    modalites_paiement: Mapped[list["ModalitePaiement"]] = relationship(
        back_populates="frais_scolarite", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<FraisScolarite id={self.id} formation_id={self.formation_id} montant={self.montant}>"