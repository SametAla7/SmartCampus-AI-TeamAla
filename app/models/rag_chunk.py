"""Modele SQLAlchemy - Table vectorielle existante rag_chunks (Prisma).

La table et ses 58 lignes existent deja en base : ce modele ne fait que les
exposer a l'ORM et ajoute des colonnes de lien/additives (aucune recreate,
aucune suppression). Le type pgvector est representation par un type SQL
minimal : aucune logique d'embedding n'est implementee ici.

Les index HNSW (cosinus) et GIN existants sont declares ici pour qu'ils soient
reproductibles depuis le modele ; avec create_all(checkfirst=True), aucun index
n'est cree sur la table deja presente.
"""

import uuid
from datetime import datetime
from enum import Enum
from typing import Optional

from sqlalchemy import JSON, DateTime, Enum as SAEnum, ForeignKey, Index, Text, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import UserDefinedType
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.document_sync_job import DocumentSyncJob
from app.models.document_version import DocumentVersion


class Vector(UserDefinedType):
    """Type pgvector minimal, avec la dimension reellement utilisee en base."""

    cache_ok = True

    def __init__(self, dimension: int = 768) -> None:
        self.dimension = dimension

    def get_col_spec(self, **kw) -> str:  # pragma: no cover - utilise par le dialecte PG
        return f"vector({self.dimension})"


class RagChunkStatut(str, Enum):
    """Statut logique d'un chunk (evite la suppression physique)."""

    ACTIVE = "ACTIVE"
    STALE = "STALE"
    DELETED = "DELETED"


_CHUNK_METADATA_TYPE = JSON().with_variant(JSONB, "postgresql")


class RagChunk(Base):
    """Chunk du corpus vectoriel, eventuellement lie a une version de document."""

    __tablename__ = "rag_chunks"
    __table_args__ = (
        # Index deja presents en base (declaratifs, non recrees par create_all).
        Index(
            "rag_chunks_embedding_idx",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("rag_chunks_metadata_idx", "metadata", postgresql_using="gin"),
        #nouvel index de nettoyage des chunks encore actifs.
        Index(
            "ix_rag_chunks_active",
            "document_version_id",
            postgresql_where=text("statut = 'ACTIVE'"),
            sqlite_where=text("statut = 'ACTIVE'"),
        ),
    )

    chunk_id: Mapped[str] = mapped_column(Text, primary_key=True)
    source_file: Mapped[str] = mapped_column(Text, nullable=False)
    institution: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    chunk_type: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # "metadata" est reserve par l'API declarative : l'attribut Python est alias.
    metadata_json: Mapped[Optional[dict]] = mapped_column("metadata", _CHUNK_METADATA_TYPE, nullable=True)
    embedding: Mapped[str] = mapped_column(Vector(768), nullable=False)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # Ajouts additifs (voir migration SQL).
    document_version_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("document_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sync_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("document_sync_jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    statut: Mapped[RagChunkStatut] = mapped_column(
        SAEnum(RagChunkStatut, name="rag_chunk_statut"),
        nullable=False,
        default=RagChunkStatut.ACTIVE,
        server_default=text("'ACTIVE'"),
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    version: Mapped[Optional[DocumentVersion]] = relationship(
        back_populates="chunks", passive_deletes=True
    )
    sync_job: Mapped[Optional[DocumentSyncJob]] = relationship(
        back_populates="chunks", passive_deletes=True
    )

    def __repr__(self) -> str:  # pragma: no cover - utilitaire de debogage
        return f"<RagChunk chunk_id={self.chunk_id} statut={self.statut.value}>"
