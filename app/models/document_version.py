"""Modele SQLAlchemy - Versions immuables d'un document."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import CHAR, CheckConstraint, DateTime, Enum as SAEnum, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.document import Document
from app.models.user import User


class DocumentVersionStatut(str, Enum):
    """Statut d'une version de document."""

    DISPONIBLE = "DISPONIBLE"
    ARCHIVE = "ARCHIVE"
    SUPPRIME = "SUPPRIME"


class DocumentVersion(Base):
    """Une ligne par version d'un document (binaire reference par storage_key)."""

    __tablename__ = "document_versions"
    __table_args__ = (
        CheckConstraint("numero > 0", name="ck_document_versions_numero"),
        CheckConstraint("taille_octets > 0", name="ck_document_versions_taille"),
        UniqueConstraint("document_id", "numero", name="uq_document_versions_document_numero"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    numero: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False, unique=True)
    nom_original: Mapped[str] = mapped_column(String(255), nullable=False)
    type_mime: Mapped[str] = mapped_column(String(100), nullable=False)
    taille_octets: Mapped[int] = mapped_column(Integer, nullable=False)
    hash_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    statut: Mapped[DocumentVersionStatut] = mapped_column(
        SAEnum(DocumentVersionStatut, name="document_version_statut"),
        nullable=False,
        default=DocumentVersionStatut.DISPONIBLE,
        server_default=text("'DISPONIBLE'"),
    )
    cree_par_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    date_creation: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    # Champs additifs du pipeline d'extraction (branche master).
    etat_extraction: Mapped[str] = mapped_column(String(20), nullable=False, default="EN_ATTENTE", server_default=text("'EN_ATTENTE'"))
    message_extraction: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    document: Mapped[Document] = relationship(back_populates="versions")
    cree_par: Mapped[Optional[User]] = relationship()
    # Les jobs ne sont pas supprimes avec la version : leur historique est conserve
    # (FK document_version_id -> SET NULL cote base, passive_deletes cote ORM).
    jobs: Mapped[list["DocumentSyncJob"]] = relationship(back_populates="version", passive_deletes=True)
    chunks: Mapped[list["RagChunk"]] = relationship(back_populates="version", passive_deletes=True)

    def __repr__(self) -> str:  # pragma: no cover - utilitaire de debogage
        return f"<DocumentVersion id={self.id} document_id={self.document_id} numero={self.numero}>"


# Import tardif : enregistre les modeles de suivi et de chunks dans le registry.
from app.models.document_sync_job import DocumentSyncJob  # noqa: E402,F401
from app.models.rag_chunk import RagChunk  # noqa: E402,F401
