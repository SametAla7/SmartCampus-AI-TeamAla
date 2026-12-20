"""Modele SQLAlchemy - Condition d'admission."""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, DateTime, Enum as SAEnum, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.publication import PublicationStatut


class ConditionAdmission(Base):
    """Condition d'admission rattachee a une formation."""

    __tablename__ = "conditions_admission"
    __table_args__ = (
        CheckConstraint(
            "statut IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')",
            name="ck_conditions_admission_statut",
        ),
        CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from",
            name="ck_conditions_admission_valid_period",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    titre: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    type_condition: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    niveau_requis: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    documents_demandes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    formation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("parcours.id", ondelete="CASCADE"), nullable=False, index=True
    )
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

    formation: Mapped["Parcours"] = relationship(back_populates="conditions_admission")
    published_by: Mapped[Optional["User"]] = relationship("User", foreign_keys=[published_by_id])

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ConditionAdmission id={self.id} titre={self.titre}>"
