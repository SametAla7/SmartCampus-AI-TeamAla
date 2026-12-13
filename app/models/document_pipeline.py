"""Version, audit and synchronization records for institutional documents."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import JSONB

from app.db.base import Base


class DocumentVersionStatut(str, Enum):
    DISPONIBLE = "DISPONIBLE"
    ARCHIVE = "ARCHIVE"
    SUPPRIME = "SUPPRIME"


class DocumentSyncOperation(str, Enum):
    ADD = "ADD"
    UPDATE = "UPDATE"
    DELETE = "DELETE"


class DocumentSyncStatut(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        CheckConstraint("numero > 0", name="ck_document_versions_numero"),
        CheckConstraint("taille_octets > 0", name="ck_document_versions_taille"),
        UniqueConstraint("document_id", "numero", name="uq_document_versions_document_numero"),
        Index("ix_document_versions_document_id", "document_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    numero: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False, unique=True)
    nom_original: Mapped[str] = mapped_column(String(255), nullable=False)
    type_mime: Mapped[str] = mapped_column(String(100), nullable=False)
    taille_octets: Mapped[int] = mapped_column(Integer, nullable=False)
    hash_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    statut: Mapped[DocumentVersionStatut] = mapped_column(
        SAEnum(DocumentVersionStatut, name="document_version_statut"),
        nullable=False,
        default=DocumentVersionStatut.DISPONIBLE,
    )
    cree_par_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    date_creation: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    etat_extraction: Mapped[str] = mapped_column(String(20), nullable=False, default="EN_ATTENTE")
    message_extraction: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    document: Mapped["Document"] = relationship(back_populates="versions")


class DocumentSyncJob(Base):
    __tablename__ = "document_sync_jobs"
    __table_args__ = (
        CheckConstraint("(document_id IS NULL) OR (document_version_id IS NULL)", name="ck_sync_job_target"),
        CheckConstraint("(date_fin IS NULL) OR (date_debut IS NULL) OR (date_fin >= date_debut)", name="ck_sync_jobs_dates"),
        CheckConstraint("max_tentatives >= 0", name="ck_sync_jobs_max_tentatives"),
        CheckConstraint("tentatives >= 0", name="ck_sync_jobs_tentatives"),
        CheckConstraint("tentatives <= max_tentatives", name="ck_sync_jobs_tentatives_max"),
        Index("ix_document_sync_jobs_document_id", "document_id"),
        Index("ix_document_sync_jobs_document_version_id", "document_version_id"),
        Index("ix_sync_jobs_statut_date", "statut", "date_creation"),
        Index(
            "uq_sync_job_active",
            "document_version_id",
            unique=True,
            postgresql_where=text("document_version_id IS NOT NULL AND statut IN ('PENDING', 'RUNNING')"),
            sqlite_where=text("document_version_id IS NOT NULL AND statut IN ('PENDING', 'RUNNING')"),
        ),
        Index(
            "uq_sync_job_active_document",
            "document_id",
            unique=True,
            postgresql_where=text("document_id IS NOT NULL AND statut IN ('PENDING', 'RUNNING')"),
            sqlite_where=text("document_id IS NOT NULL AND statut IN ('PENDING', 'RUNNING')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    document_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("document_versions.id", ondelete="SET NULL"), nullable=True)
    operation: Mapped[DocumentSyncOperation] = mapped_column(SAEnum(DocumentSyncOperation, name="sync_operation"), nullable=False)
    statut: Mapped[DocumentSyncStatut] = mapped_column(
        SAEnum(DocumentSyncStatut, name="sync_statut"), nullable=False, default=DocumentSyncStatut.PENDING
    )
    tentatives: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_tentatives: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    derniere_erreur: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    demande_par_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    date_creation: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    date_debut: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    date_fin: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    date_heartbeat: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class DocumentAuditEvent(Base):
    """Immutable per-action audit trail, separate from coalesced worker jobs."""

    __tablename__ = "document_audit_events"
    __table_args__ = (
        Index("ix_document_audit_events_document_date", "document_id", "date_creation"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    document_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("document_versions.id", ondelete="SET NULL"), nullable=True)
    acteur_id: Mapped[Optional[uuid.UUID]] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict)
    date_creation: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
