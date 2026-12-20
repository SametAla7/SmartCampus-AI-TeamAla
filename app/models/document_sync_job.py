"""Modele SQLAlchemy - Suivi des traitements de synchronisation vectorielle."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Optional

from sqlalchemy import CheckConstraint, DateTime, Enum as SAEnum, ForeignKey, Index, Integer, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.user import User

if TYPE_CHECKING:  # evite les imports circulaires ; registry complete par app.models
    from app.models.document import Document
    from app.models.document_version import DocumentVersion
    from app.models.rag_chunk import RagChunk


class SyncOperation(str, Enum):
    """Operation de synchronisation demandee."""

    ADD = "ADD"
    UPDATE = "UPDATE"
    DELETE = "DELETE"


class SyncJobStatut(str, Enum):
    """Etat d'avancement d'un traitement."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class DocumentSyncJob(Base):
    """File de suivi des traitements (aucune logique d'embedding ici).

    Un job vise soit une version, soit directement un document (utile pour un
    DELETE portant sur toutes ses versions). Au plus une des deux cibles doit
    etre renseignee ; les deux peuvent devenir NULL apres suppression physique,
    afin de conserver l'historique du traitement.
    """

    __tablename__ = "document_sync_jobs"
    __table_args__ = (
        CheckConstraint("tentatives >= 0", name="ck_sync_jobs_tentatives"),
        CheckConstraint("max_tentatives >= 0", name="ck_sync_jobs_max_tentatives"),
        CheckConstraint("tentatives <= max_tentatives", name="ck_sync_jobs_tentatives_max"),
        CheckConstraint(
            "date_fin IS NULL OR date_debut IS NULL OR date_fin >= date_debut",
            name="ck_sync_jobs_dates",
        ),
        CheckConstraint(
            "document_id IS NULL OR document_version_id IS NULL",
            name="ck_sync_job_target",
        ),
        Index(
            "uq_sync_job_active",
            "document_version_id",
            unique=True,
            postgresql_where=text("statut IN ('PENDING', 'RUNNING')"),
            sqlite_where=text("statut IN ('PENDING', 'RUNNING')"),
        ),
        Index(
            "uq_sync_job_active_document",
            "document_id",
            unique=True,
            postgresql_where=text("statut IN ('PENDING', 'RUNNING')"),
            sqlite_where=text("statut IN ('PENDING', 'RUNNING')"),
        ),
        Index("ix_sync_jobs_statut_date", "statut", "date_creation"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    document_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("document_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    operation: Mapped[SyncOperation] = mapped_column(SAEnum(SyncOperation, name="sync_operation"), nullable=False)
    statut: Mapped[SyncJobStatut] = mapped_column(
        SAEnum(SyncJobStatut, name="sync_statut"),
        nullable=False,
        default=SyncJobStatut.PENDING,
        server_default=text("'PENDING'"),
    )
    tentatives: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    max_tentatives: Mapped[int] = mapped_column(Integer, nullable=False, default=3, server_default=text("3"))
    derniere_erreur: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    demande_par_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    date_creation: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    date_debut: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    date_fin: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    date_heartbeat: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    document: Mapped[Optional["Document"]] = relationship(back_populates="sync_jobs", passive_deletes=True)
    version: Mapped[Optional["DocumentVersion"]] = relationship(back_populates="jobs", passive_deletes=True)
    demande_par: Mapped[Optional[User]] = relationship()
    chunks: Mapped[list["RagChunk"]] = relationship(back_populates="sync_job", passive_deletes=True)

    def __repr__(self) -> str:  # pragma: no cover - utilitaire de debogage
        return f"<DocumentSyncJob id={self.id} operation={self.operation.value} statut={self.statut.value}>"
