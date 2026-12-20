"""Tests - Modeles de gestion des documents, versions et synchronisation.

Ces tests utilisent la base SQLite isolee de tests/conftest.py : ils ne touchent
jamais la base Prisma et ne lancent aucun embedding.
"""

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateIndex, CreateTable

from app.models.candidature import Candidature
from app.models.document import Document, DocumentStatut
from app.models.document_sync_job import DocumentSyncJob, SyncJobStatut, SyncOperation
from app.models.document_version import DocumentVersion, DocumentVersionStatut
from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.rag_chunk import RagChunk, RagChunkStatut
from app.models.user import UserRole
from tests.conftest import create_user


def _candidature(db):
    parcours = Parcours(nom="Informatique", description="test", etablissement=ParcoursEtablissement.IIT)
    db.add(parcours)
    db.commit()
    db.refresh(parcours)
    user = create_user(db, "Candidat", f"cand-{uuid.uuid4()}@test.com", role=UserRole.CANDIDAT)
    candidature = Candidature(candidat_id=user.id, parcours_id=parcours.id)
    db.add(candidature)
    db.commit()
    db.refresh(candidature)
    return candidature, user


def _document(db, candidature, user):
    document = Document(
        candidature_id=candidature.id,
        nom="cv.pdf",
        type="application/pdf",
        taille_octets=120,
        storage_key=str(uuid.uuid4()),
        ajoute_par_id=user.id,
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    return document


def _version(db, document, user, numero=1):
    version = DocumentVersion(
        document_id=document.id,
        numero=numero,
        storage_key=str(uuid.uuid4()),
        nom_original="cv.pdf",
        type_mime="application/pdf",
        taille_octets=120,
        hash_sha256="a" * 64,
        cree_par_id=user.id,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return version


def test_document_versions_crud_relation_and_cascade(db_session):
    candidature, user = _candidature(db_session)
    document = _document(db_session, candidature, user)

    assert document.statut == DocumentStatut.ACTIF
    assert document.version_courante == 1
    assert document.ajoute_par.id == user.id

    version = _version(db_session, document, user)
    assert version.statut == DocumentVersionStatut.DISPONIBLE
    assert version.document.id == document.id
    assert document.versions[0].id == version.id

    # UPDATE (changement de statut logique, aucune suppression physique).
    version.statut = DocumentVersionStatut.ARCHIVE
    document.version_courante = 2
    db_session.commit()
    assert db_session.get(DocumentVersion, version.id).statut == DocumentVersionStatut.ARCHIVE
    assert db_session.get(Document, document.id).version_courante == 2

    # Contrainte d'unicite (document_id, numero).
    doublon = DocumentVersion(
        document_id=document.id,
        numero=1,
        storage_key=str(uuid.uuid4()),
        nom_original="cv.pdf",
        type_mime="application/pdf",
        taille_octets=120,
        hash_sha256="b" * 64,
    )
    db_session.add(doublon)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # DELETE en cascade depuis le document parent.
    db_session.delete(db_session.get(Document, document.id))
    db_session.commit()
    assert db_session.get(Document, document.id) is None
    assert db_session.get(DocumentVersion, version.id) is None


def test_sync_job_crud_and_single_active_job(db_session):
    candidature, user = _candidature(db_session)
    document = _document(db_session, candidature, user)
    version = _version(db_session, document, user)

    job = DocumentSyncJob(
        document_version_id=version.id,
        operation=SyncOperation.ADD,
        demande_par_id=user.id,
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    assert job.statut == SyncJobStatut.PENDING
    assert job.tentatives == 0 and job.max_tentatives == 3
    assert job.version.id == version.id
    assert version.jobs[0].id == job.id

    job.statut = SyncJobStatut.RUNNING
    job.tentatives = 1
    job.date_debut = datetime.now(timezone.utc)
    db_session.commit()
    assert db_session.get(DocumentSyncJob, job.id).statut == SyncJobStatut.RUNNING

    # Un seul traitement PENDING/RUNNING par version (index partiel unique).
    db_session.add(DocumentSyncJob(document_version_id=version.id, operation=SyncOperation.UPDATE))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    job = db_session.get(DocumentSyncJob, job.id)
    job.statut = SyncJobStatut.SUCCESS
    job.date_fin = datetime.now(timezone.utc)
    db_session.commit()
    second_job = DocumentSyncJob(document_version_id=version.id, operation=SyncOperation.UPDATE)
    db_session.add(second_job)
    db_session.commit()
    assert db_session.get(DocumentSyncJob, second_job.id).operation == SyncOperation.UPDATE


def test_rag_chunk_links_metadata_and_soft_delete(db_session):
    candidature, user = _candidature(db_session)
    document = _document(db_session, candidature, user)
    version = _version(db_session, document, user)
    job = DocumentSyncJob(document_version_id=version.id, operation=SyncOperation.ADD)
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    chunk = RagChunk(
        chunk_id="test-chunk-1",
        source_file="programme.pdf",
        institution="IIT",
        chunk_type="formation",
        content="Contenu de test",
        metadata_json={"page": 1, "titre": "Informatique"},
        embedding="[0.0, 1.0]",
        created_at=datetime.now(timezone.utc),
        document_version_id=version.id,
        sync_job_id=job.id,
    )
    db_session.add(chunk)
    db_session.commit()
    db_session.refresh(chunk)

    assert chunk.statut == RagChunkStatut.ACTIVE
    assert chunk.metadata_json == {"page": 1, "titre": "Informatique"}
    assert chunk.version.id == version.id
    assert chunk.sync_job.id == job.id
    assert version.chunks[0].chunk_id == "test-chunk-1"
    assert job.chunks[0].chunk_id == "test-chunk-1"

    # UPDATE (statut STALE : remplacement sans suppression physique en production).
    chunk.statut = RagChunkStatut.STALE
    chunk.updated_at = datetime.now(timezone.utc)
    db_session.commit()
    assert db_session.get(RagChunk, "test-chunk-1").statut == RagChunkStatut.STALE

    # DELETE (unicement dans le cadre du test de CRUD).
    db_session.delete(db_session.get(RagChunk, "test-chunk-1"))
    db_session.commit()
    assert db_session.get(RagChunk, "test-chunk-1") is None


def test_document_level_delete_job_and_target_constraints(db_session):
    """F-04/F-05 : un job DELETE peut viser le document, pas seulement une version."""
    candidature, user = _candidature(db_session)
    document = _document(db_session, candidature, user)

    job = DocumentSyncJob(document_id=document.id, operation=SyncOperation.DELETE)
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    assert job.version is None
    assert job.document.id == document.id
    assert document.sync_jobs[0].id == job.id

    # Un seul job actif par document (index partiel unique).
    db_session.add(DocumentSyncJob(document_id=document.id, operation=SyncOperation.DELETE))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # Cible unique : ni document ET version, ni aucun des deux.
    db_session.add(
        DocumentSyncJob(
            document_id=document.id,
            document_version_id=uuid.uuid4(),
            operation=SyncOperation.DELETE,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
    # Les deux cibles peuvent devenir NULL apres suppression physique : c'est
    # ce qui permet de conserver l'historique du job.


def test_sync_job_attempt_and_date_constraints(db_session):
    """F-05 : tentatives <= max_tentatives et coherences des dates."""
    candidature, user = _candidature(db_session)
    document = _document(db_session, candidature, user)
    job = DocumentSyncJob(document_id=document.id, operation=SyncOperation.ADD)
    db_session.add(job)
    db_session.commit()

    job.tentatives = 4
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    job = db_session.get(DocumentSyncJob, job.id)
    job.tentatives = 0
    job.date_debut = datetime.now(timezone.utc)
    db_session.commit()

    job.date_fin = job.date_debut - timedelta(hours=1)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    job = db_session.get(DocumentSyncJob, job.id)
    job.date_fin = job.date_debut + timedelta(hours=1)
    db_session.commit()
    assert db_session.get(DocumentSyncJob, job.id).date_fin is not None


def test_job_history_survives_version_deletion(db_session):
    """F-01 : les jobs DELETE ne sont pas supprimes avec la version."""
    candidature, user = _candidature(db_session)
    document = _document(db_session, candidature, user)
    version = _version(db_session, document, user)
    job = DocumentSyncJob(document_version_id=version.id, operation=SyncOperation.DELETE)
    db_session.add(job)
    db_session.commit()

    db_session.delete(db_session.get(DocumentVersion, version.id))
    db_session.commit()

    # En PostgreSQL, document_version_id passe a NULL (ON DELETE SET NULL) et la
    # ligne de job reste : l'historique du traitement DELETE est preserve.
    assert db_session.get(DocumentSyncJob, job.id) is not None


def test_models_match_migration_ddl():
    """F-06/F-08 : types et index declares cote ORM doivent coller au SQL."""
    pg = postgresql.dialect()

    document_ddl = str(CreateTable(Document.__table__).compile(dialect=pg))
    assert "date_ajout TIMESTAMP WITH TIME ZONE" in document_ddl

    job_ddl = str(CreateTable(DocumentSyncJob.__table__).compile(dialect=pg))
    for name in (
        "ck_sync_jobs_tentatives",
        "ck_sync_jobs_max_tentatives",
        "ck_sync_jobs_tentatives_max",
        "ck_sync_jobs_dates",
        "ck_sync_job_target",
    ):
        assert f"CONSTRAINT {name}" in job_ddl
    assert "date_heartbeat TIMESTAMP WITH TIME ZONE" in job_ddl

    rag_ddl = str(CreateTable(RagChunk.__table__).compile(dialect=pg))
    assert "chunk_id TEXT NOT NULL" in rag_ddl
    assert "embedding vector(768) NOT NULL" in rag_ddl

    indexes = {index.name: index for index in RagChunk.__table__.indexes}
    assert {"rag_chunks_embedding_idx", "rag_chunks_metadata_idx", "ix_rag_chunks_active"} <= set(indexes)

    hnsw_ddl = str(CreateIndex(indexes["rag_chunks_embedding_idx"]).compile(dialect=pg))
    assert "USING hnsw" in hnsw_ddl
    assert "vector_cosine_ops" in hnsw_ddl
    assert "USING gin" in str(CreateIndex(indexes["rag_chunks_metadata_idx"]).compile(dialect=pg))


def test_migration_scripts_contain_safety_guards():
    """F-02/F-07 : garde-fous presents dans les scripts, sans les executer."""
    migrations = Path(__file__).resolve().parents[1] / "migrations"
    up_sql = (migrations / "0001_document_management_up.sql").read_text(encoding="utf-8")
    down_sql = (migrations / "0001_document_management_down.sql").read_text(encoding="utf-8")

    for marker in (
        "pg_namespace n ON n.oid = t.typnamespace",
        "uq_sync_job_active_document",
        "smartcampus_recover_stale_sync_jobs",
        "smartcampus_mark_chunks_deleted_document()",
        "smartcampus_mark_chunks_deleted_version()",
        "smartcampus_rag_chunk_prevent_orphan()",
        "trg_rag_chunks_bu_prevent_orphan",
        "SET search_path FROM CURRENT",
        "schema_migrations",
        "ck_sync_jobs_tentatives_max",
        "data_type = 'timestamp without time zone'",
    ):
        assert marker in up_sql

    assert "NON REVERSIBLE" in down_sql
    assert "smartcampus.allow_destructive_rollback" in down_sql
    assert "DROP TYPE IF EXISTS rag_chunk_statut" in down_sql


def test_soft_delete_p1_sql_contract():
    """P1 : le contrat SQL de suppression logique doit rester explicite.

    SQLite n'execute pas ces triggers ; ce test verifie que le script UP porte
    bien les regles validees par le harness PostgreSQL reel et que le DOWN
    supprime les helpers associes. Le comportement reel est teste par
    tests/postgres/real_0001_triggers.py.
    """
    migrations = Path(__file__).resolve().parents[1] / "migrations"
    up_sql = (migrations / "0001_document_management_up.sql").read_text(encoding="utf-8")
    down_sql = (migrations / "0001_document_management_down.sql").read_text(encoding="utf-8")

    # Helpers partages (une seule implementation de la suppression logique).
    assert "CREATE OR REPLACE FUNCTION smartcampus_soft_delete_document(p_document_id UUID)" in up_sql
    assert "CREATE OR REPLACE FUNCTION smartcampus_soft_delete_version(p_version_id UUID)" in up_sql
    assert "DROP FUNCTION IF EXISTS smartcampus_soft_delete_document(uuid)" in down_sql
    assert "DROP FUNCTION IF EXISTS smartcampus_soft_delete_version(uuid)" in down_sql

    def function_body(name: str) -> str:
        start = up_sql.index(f"FUNCTION {name}(")
        end = up_sql.index("END $$;", start)
        return up_sql[start:end]

    doc_fn = function_body("smartcampus_soft_delete_document")
    assert "UPDATE rag_chunks c" in doc_fn
    assert "UPDATE document_versions" in doc_fn
    assert "statut <> 'DELETED'" in doc_fn
    assert "statut <> 'SUPPRIME'" in doc_fn

    # Le trigger document et le trigger version ne reecrivent pas une valeur
    # identique : aucune boucle et aucune mise a jour inutile.
    for name in (
        "smartcampus_mark_chunks_deleted_document",
        "smartcampus_mark_chunks_deleted_version",
    ):
        assert "OLD.statut IS DISTINCT FROM NEW.statut" in function_body(name)

    # Job DELETE : cible document => document + versions + chunks ;
    # cible version => cette version et ses chunks uniquement.
    job_fn = function_body("smartcampus_mark_chunks_deleted_sync_job")
    assert "NEW.operation = 'DELETE'" in job_fn
    assert "NEW.statut = 'SUCCESS'" in job_fn
    assert "UPDATE documents" in job_fn
    assert "UPDATE document_versions" in job_fn
    assert "smartcampus_soft_delete_document(NEW.document_id)" in job_fn
    assert "smartcampus_soft_delete_version(NEW.document_version_id)" in job_fn
    assert "OLD.statut IS DISTINCT FROM NEW.statut" in job_fn

    # Les deux cibles restent exclusives dans le modele.
    assert DocumentSyncJob.__table__.c.document_id.nullable
    assert DocumentSyncJob.__table__.c.document_version_id.nullable
    assert any(
        "document_id IS NULL OR document_version_id IS NULL" in str(constraint.sqltext)
        for constraint in DocumentSyncJob.__table__.constraints
        if hasattr(constraint, "sqltext")
    )
