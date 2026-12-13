"""Modeles SQLAlchemy - Document."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.candidature import Candidature
from app.models.user import User


class DocumentStatut(str, Enum):
    ACTIF = "ACTIF"
    ARCHIVE = "ARCHIVE"
    SUPPRIME = "SUPPRIME"


class Document(Base):
    """Un document rattache a une candidature.

    Le contenu binaire n'est pas stocke en base : seuls les metadonnees
    (nom, type, taille, stockage) sont persistees. Le stockage binaire
    utilise une solution de stockage adaptee (systeme de fichiers local en
    developpement, bucket S3-compatible en production).
    """

    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    candidature_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("candidatures.id", ondelete="CASCADE"), nullable=True, index=True)
    nom: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[str] = mapped_column(String(100), nullable=False)
    taille_octets: Mapped[int] = mapped_column(Integer, nullable=True)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    date_ajout: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    statut: Mapped[DocumentStatut] = mapped_column(SAEnum(DocumentStatut, name="document_statut"), nullable=False, default=DocumentStatut.ACTIF)
    version_courante: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    hash_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    date_modification: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ajoute_par_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    titre: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    categorie: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    institution: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    parcours_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("parcours.id", ondelete="SET NULL"), nullable=True)
    statut_publication: Mapped[str] = mapped_column(String(20), nullable=False, default="BROUILLON")
    date_publication: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    candidature: Mapped[Optional[Candidature]] = relationship(back_populates="documents")
    versions: Mapped[list["DocumentVersion"]] = relationship(back_populates="document", cascade="all, delete-orphan", order_by="DocumentVersion.numero")
    ajoute_par: Mapped[Optional[User]] = relationship(foreign_keys=[ajoute_par_id])

    def __repr__(self) -> str:  # pragma: no cover - utilitaire de debogage
        return f"<Document id={self.id} candidature_id={self.candidature_id} nom={self.nom}>"
