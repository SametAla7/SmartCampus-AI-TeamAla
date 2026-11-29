"""Modeles SQLAlchemy - Document et relations de versionnage."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import CHAR, CheckConstraint, DateTime, Enum as SAEnum, ForeignKey, Index, Integer, String, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.candidature import Candidature
from app.models.user import User


class DocumentStatut(str, Enum):
    """Statut logique d'un document (aucune suppression physique dans le flux metier)."""

    ACTIF = "ACTIF"
    ARCHIVE = "ARCHIVE"
    SUPPRIME = "SUPPRIME"


class Document(Base):
    """Metadonnees d'un document rattache a une candidature.

    Le binaire reste hors base (DOCUMENT_STORAGE_PATH). Les versions immuables
    sont decrites par DocumentVersion ; le comportement d'upload/telechargement
    existant n'est pas modifie.
    """

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("version_courante > 0", name="ck_documents_version_courante"),
        Index("ix_documents_candidature_statut", "candidature_id", "statut"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    candidature_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("candidatures.id", ondelete="CASCADE"), nullable=False, index=True)
    nom: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[str] = mapped_column(String(100), nullable=False)
    taille_octets: Mapped[int] = mapped_column(Integer, nullable=True)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    date_ajout: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    # Ajouts additifs (voir migrations/0001_document_management_up.sql).
    statut: Mapped[DocumentStatut] = mapped_column(
        SAEnum(DocumentStatut, name="document_statut"),
        nullable=False,
        default=DocumentStatut.ACTIF,
        server_default=text("'ACTIF'"),
    )
    version_courante: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    hash_sha256: Mapped[Optional[str]] = mapped_column(CHAR(64), nullable=True)
    date_modification: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ajoute_par_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    candidature: Mapped[Candidature] = relationship(back_populates="documents")
    versions: Mapped[list["DocumentVersion"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )
    # Jobs au niveau document (ex. DELETE de toutes les versions) : l'historique
    # est conserve apres suppression physique grace aux FK ON DELETE SET NULL.
    sync_jobs: Mapped[list["DocumentSyncJob"]] = relationship(
        back_populates="document", passive_deletes=True
    )
    ajoute_par: Mapped[Optional[User]] = relationship()

    def __repr__(self) -> str:  # pragma: no cover - utilitaire de debogage
        return f"<Document id={self.id} candidature_id={self.candidature_id} nom={self.nom}>"


# Import tardif : enregistre les modeles lies dans le registry avant configuration des mappers.
from app.models.document_version import DocumentVersion  # noqa: E402,F401
