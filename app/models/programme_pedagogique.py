"""Modele SQLAlchemy - Programme pedagogique."""

import uuid
from typing import Optional

from sqlalchemy import ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ProgrammePedagogique(Base):
    """Programme pedagogique d'une formation/specialite."""

    __tablename__ = "programmes_pedagogiques"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    titre: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    niveau: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    formation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("parcours.id", ondelete="CASCADE"), nullable=False, index=True
    )
    specialite_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("specialites.id", ondelete="SET NULL"), nullable=True, index=True
    )

    formation: Mapped["Parcours"] = relationship(back_populates="programmes_pedagogiques")
    specialite: Mapped[Optional["Specialite"]] = relationship(back_populates="programmes")
    matieres: Mapped[list["Matiere"]] = relationship(back_populates="programme", cascade="all, delete-orphan")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ProgrammePedagogique id={self.id} titre={self.titre}>"
