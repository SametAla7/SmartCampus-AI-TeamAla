"""Journal d'audit immuable des documents (flux catalogage/master)."""

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import DateTime, ForeignKey, Index, JSON, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DocumentAuditEvent(Base):
    """Evenement d'audit par action, distinct des jobs de synchronisation."""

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
