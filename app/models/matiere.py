"""Modele SQLAlchemy - Matiere."""

import uuid
from typing import Optional

from sqlalchemy import Float, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Matiere(Base):
    """Matiere appartenant a un programme pedagogique."""

    __tablename__ = "matieres"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    nom: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    code: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    credits: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    semestre: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    programme_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("programmes_pedagogiques.id", ondelete="CASCADE"), nullable=False, index=True
    )

    programme: Mapped["ProgrammePedagogique"] = relationship(back_populates="matieres")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Matiere id={self.id} nom={self.nom}>"
