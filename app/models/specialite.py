"""Modele SQLAlchemy - Specialite."""

import uuid
from typing import Optional

from sqlalchemy import ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Specialite(Base):
    """Specialite rattachee a une formation (parcours)."""

    __tablename__ = "specialites"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    nom: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    code: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    formation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("parcours.id", ondelete="CASCADE"), nullable=False, index=True
    )

    formation: Mapped["Parcours"] = relationship(back_populates="specialites")
    programmes: Mapped[list["ProgrammePedagogique"]] = relationship(
        back_populates="specialite", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Specialite id={self.id} nom={self.nom}>"
