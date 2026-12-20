"""Harness PostgreSQL reel - migration 0001, correction P1.

Ce script n'est PAS collecte par pytest (nom sans prefixe ``test_``). Il cree
une base PostgreSQL LOCALE isolee, applique le UP pour de vrai, execute les
scenarios de triggers, puis supprime la base.

Important :
    * il ne lit que la configuration PostgreSQL locale d'Odoo (localhost) ;
    * il ne se connecte jamais a Prisma et n'execute aucun rollback ;
    * il ne modifie aucune donnee existante (schema "Prisma-like" recrue).
    * pgvector n'etant pas installe localement, l'embedding est represente par
      TEXT et l'index HNSW par un btree analogue. L'index GIN est reel.

Usage :
    python tests/postgres/real_0001_triggers.py
"""

from __future__ import annotations

import configparser
import json
import uuid
from pathlib import Path

import psycopg
from psycopg.errors import CheckViolation, UniqueViolation

ROOT = Path(__file__).resolve().parents[2]
UP_SQL = (ROOT / "migrations" / "0001_document_management_up.sql").read_text(encoding="utf-8")
ODOO_CONF = Path(r"C:\Program Files\Odoo 19.0.20260202\server\odoo.conf")

RESULTS: list[tuple[str, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    status = "PASS" if ok else "FAIL"
    RESULTS.append((name, status, detail))
    print(f"{status} {name}" + (f" | {detail}" if detail else ""))


def local_admin_dsn() -> tuple[str, str, str, str, str]:
    cfg = configparser.ConfigParser()
    if not ODOO_CONF.exists():
        raise RuntimeError(f"Configuration PostgreSQL locale introuvable : {ODOO_CONF}")
    cfg.read(ODOO_CONF, encoding="utf-8")
    opt = cfg["options"]
    host = opt.get("db_host", "127.0.0.1")
    # Garde-fou : ce harness doit rester strictement local.
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError(f"Refus de connexion non locale : {host}")
    return host, opt.get("db_port", "5432"), opt.get("db_user", "postgres"), opt.get("db_password", ""), host


def main() -> int:
    host, port, user, password, host_for_dsn = local_admin_dsn()
    base = f"host={host_for_dsn} port={port} dbname={{db}} user={user} password={password}"
    print("CONFIG: local PostgreSQL uniquement (mot de passe non affiche)")

    db = "smartcampus_p1_" + uuid.uuid4().hex[:10]
    admin = psycopg.connect(base.format(db="postgres"), autocommit=True)
    conn = None
    try:
        admin.execute(f"CREATE DATABASE {db}")
        conn = psycopg.connect(base.format(db=db), autocommit=True)
        c = conn

        # --- Schema "Prisma-like" minimal, sans toucher a une base existante ---
        c.execute(
            """
            CREATE TABLE users (id UUID PRIMARY KEY);
            CREATE TABLE documents (
                id UUID PRIMARY KEY, candidature_id UUID, nom TEXT NOT NULL,
                type TEXT NOT NULL, taille_octets INTEGER, storage_key TEXT NOT NULL,
                date_ajout TIMESTAMP NOT NULL
            );
            CREATE TABLE rag_chunks (
                chunk_id TEXT PRIMARY KEY, source_file TEXT NOT NULL,
                institution TEXT NOT NULL, entity_id TEXT, chunk_type TEXT NOT NULL,
                content TEXT NOT NULL, metadata JSONB, embedding TEXT NOT NULL,
                created_at TIMESTAMP
            );
            """
        )
        legacy: list[str] = []
        for i in range(58):
            cid = f"legacy-{i:03d}"
            c.execute(
                """INSERT INTO rag_chunks
                   (chunk_id, source_file, institution, entity_id, chunk_type,
                    content, metadata, embedding, created_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,now())""",
                (cid, "corpus.pdf", "IIT", None, "formation", f"contenu {i}",
                 json.dumps({"page": i, "source": "corpus"}), "[0.0]*768"),
            )
            legacy.append(cid)
        c.execute("CREATE INDEX rag_chunks_embedding_idx ON rag_chunks (embedding)")
        c.execute("CREATE INDEX rag_chunks_metadata_idx ON rag_chunks USING gin (metadata)")

        rows_before = c.execute(
            """SELECT chunk_id, source_file, institution, entity_id, chunk_type,
                      content, metadata::text, embedding
                 FROM rag_chunks ORDER BY chunk_id"""
        ).fetchall()
        idx_before = {r[0] for r in c.execute("SELECT indexname FROM pg_indexes WHERE tablename='rag_chunks'")}

        c.execute(UP_SQL)
        check("UP execute reellement sur PostgreSQL", True)

        rows_after = c.execute(
            """SELECT chunk_id, source_file, institution, entity_id, chunk_type,
                      content, metadata::text, embedding
                 FROM rag_chunks ORDER BY chunk_id"""
        ).fetchall()
        idx_after = {r[0] for r in c.execute("SELECT indexname FROM pg_indexes WHERE tablename='rag_chunks'")}
        check("58 chunks historiques intacts", rows_before == rows_after and len(rows_after) == 58,
              f"count={len(rows_after)}")
        check("Index HNSW(analogue)/GIN preexistants conserves", idx_before <= idx_after,
              f"manquants={sorted(idx_before - idx_after)}")
        check("Colonne embedding non modifiee",
              c.execute("""SELECT data_type FROM information_schema.columns
                           WHERE table_name='rag_chunks' AND column_name='embedding'""").fetchone()[0] == "text")
        check("schema_migrations enregistre 0001",
              c.execute("SELECT COUNT(*) FROM schema_migrations WHERE version='0001'").fetchone()[0] == 1)

        def mkdoc() -> uuid.UUID:
            did = uuid.uuid4()
            c.execute(
                """INSERT INTO documents (id,candidature_id,nom,type,taille_octets,storage_key,date_ajout)
                   VALUES (%s,%s,%s,%s,%s,%s,now())""",
                (did, uuid.uuid4(), "cv.pdf", "application/pdf", 100, str(uuid.uuid4())),
            )
            return did

        def mkver(did: uuid.UUID, numero: int) -> uuid.UUID:
            vid = uuid.uuid4()
            c.execute(
                """INSERT INTO document_versions
                   (id,document_id,numero,storage_key,nom_original,type_mime,taille_octets,hash_sha256)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                (vid, did, numero, str(uuid.uuid4()), "cv.pdf", "application/pdf", 100, "a" * 64),
            )
            return vid

        def mkchunk(cid: str, vid: uuid.UUID) -> None:
            c.execute(
                """INSERT INTO rag_chunks
                   (chunk_id,source_file,institution,chunk_type,content,metadata,embedding,
                    created_at,document_version_id,statut)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,now(),%s,'ACTIVE')""",
                (cid, "cv.pdf", "IIT", "formation", "x", json.dumps({}), "[0.0]*768", vid),
            )

        def mkjob(operation: str = "DELETE", did: uuid.UUID | None = None,
                  vid: uuid.UUID | None = None, statut: str = "PENDING",
                  tentatives: int = 0, max_t: int = 3) -> uuid.UUID:
            jid = uuid.uuid4()
            c.execute(
                """INSERT INTO document_sync_jobs
                   (id,document_id,document_version_id,operation,statut,tentatives,max_tentatives,date_creation)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,now())""",
                (jid, did, vid, operation, statut, tentatives, max_t),
            )
            return jid

        def chunk_statut(cid: str) -> str:
            return c.execute("SELECT statut::text FROM rag_chunks WHERE chunk_id=%s", (cid,)).fetchone()[0]

        def chunk_link(cid: str):
            return c.execute("SELECT document_version_id FROM rag_chunks WHERE chunk_id=%s", (cid,)).fetchone()[0]

        def version_statut(vid: uuid.UUID) -> str:
            return c.execute("SELECT statut::text FROM document_versions WHERE id=%s", (vid,)).fetchone()[0]

        def doc_statut(did: uuid.UUID) -> str:
            return c.execute("SELECT statut::text FROM documents WHERE id=%s", (did,)).fetchone()[0]

        def xmins(table: str, ids: list) -> dict:
            if not ids:
                return {}
            placeholders = ",".join(["%s"] * len(ids))
            return {r[0]: r[1] for r in c.execute(
                f"SELECT id, xmin::text FROM {table} WHERE id IN ({placeholders})", ids
            )}

        def chunk_xmins(ids: list[str]) -> dict:
            placeholders = ",".join(["%s"] * len(ids))
            return {r[0]: r[1] for r in c.execute(
                f"SELECT chunk_id, xmin::text FROM rag_chunks WHERE chunk_id IN ({placeholders})", ids
            )}

        # --- A. Suppression logique document (P1) ---
        d1 = mkdoc()
        v1a, v1b = mkver(d1, 1), mkver(d1, 2)
        mkchunk("a1", v1a)
        mkchunk("a2", v1b)
        j1 = mkjob(did=d1)
        c.execute("UPDATE documents SET statut='SUPPRIME' WHERE id=%s", (d1,))
        check("A1 chunks de toutes les versions -> DELETED",
              chunk_statut("a1") == "DELETED" and chunk_statut("a2") == "DELETED")
        check("A2 versions conservees physiquement",
              c.execute("SELECT COUNT(*) FROM document_versions WHERE document_id=%s", (d1,)).fetchone()[0] == 2)
        check("A3 versions -> SUPPRIME (correction P1)",
              version_statut(v1a) == "SUPPRIME" and version_statut(v1b) == "SUPPRIME",
              f"statuts={[version_statut(v1a), version_statut(v1b)]}")
        check("A4 historique du job DELETE conserve",
              c.execute("SELECT COUNT(*) FROM document_sync_jobs WHERE id=%s", (j1,)).fetchone()[0] == 1)

        # Idempotence : rejouer le meme UPDATE ne doit reecrire aucune ligne.
        # Le snapshot est pris APRES la premiere suppression.
        before_x = chunk_xmins(["a1", "a2"])
        c.execute("UPDATE documents SET statut='SUPPRIME' WHERE id=%s", (d1,))
        check("A5 replay SUPPRIME->SUPPRIME : aucune ecriture (xmin stable)",
              chunk_xmins(["a1", "a2"]) == before_x)

        # --- B. Suppression physique document ---
        d2 = mkdoc()
        v2 = mkver(d2, 1)
        mkchunk("b1", v2)
        j2v, j2d = mkjob(vid=v2), mkjob(did=d2)
        c.execute("DELETE FROM documents WHERE id=%s", (d2,))
        check("B1 chunk DELETED et delie", chunk_statut("b1") == "DELETED" and chunk_link("b1") is None)
        check("B2 versions supprimees par cascade",
              c.execute("SELECT COUNT(*) FROM document_versions WHERE document_id=%s", (d2,)).fetchone()[0] == 0)
        rows = c.execute(
            "SELECT document_id, document_version_id FROM document_sync_jobs WHERE id IN (%s,%s)", (j2v, j2d)
        ).fetchall()
        check("B3 jobs conserves et delies", len(rows) == 2 and all(r[0] is None and r[1] is None for r in rows))

        # --- C. Suppression d'une version ---
        d3 = mkdoc()
        v3a, v3b = mkver(d3, 1), mkver(d3, 2)
        mkchunk("c1", v3a)
        mkchunk("c2", v3b)
        j3 = mkjob(vid=v3a)
        c.execute("DELETE FROM document_versions WHERE id=%s", (v3a,))
        check("C1 chunk de la version DELETED et delie",
              chunk_statut("c1") == "DELETED" and chunk_link("c1") is None)
        check("C2 autre version intacte", chunk_statut("c2") == "ACTIVE")
        jr = c.execute("SELECT document_version_id FROM document_sync_jobs WHERE id=%s", (j3,)).fetchone()
        check("C3 job conserve et delie", jr is not None and jr[0] is None)

        # --- D. Deliage manuel ---
        d4 = mkdoc()
        v4 = mkver(d4, 1)
        mkchunk("d1", v4)
        c.execute("UPDATE rag_chunks SET document_version_id=NULL WHERE chunk_id='d1'")
        check("D1 chunk ACTIF delie manuellement -> DELETED", chunk_statut("d1") == "DELETED")

        # --- E1. Job DELETE niveau document -> SUCCESS (P1) ---
        d5 = mkdoc()
        v5a, v5b = mkver(d5, 1), mkver(d5, 2)
        mkchunk("e1", v5a)
        mkchunk("e2", v5b)
        j5 = mkjob(did=d5)
        c.execute("UPDATE document_sync_jobs SET statut='SUCCESS', date_fin=now() WHERE id=%s", (j5,))
        check("E1-a document -> SUPPRIME", doc_statut(d5) == "SUPPRIME")
        check("E1-b toutes les versions -> SUPPRIME",
              version_statut(v5a) == "SUPPRIME" and version_statut(v5b) == "SUPPRIME")
        check("E1-c tous les chunks -> DELETED",
              chunk_statut("e1") == "DELETED" and chunk_statut("e2") == "DELETED")
        check("E1-d job SUCCESS conserve",
              c.execute("SELECT COUNT(*) FROM document_sync_jobs WHERE id=%s", (j5,)).fetchone()[0] == 1)

        # Snapshots apres le premier SUCCESS, puis rejeu du meme statut.
        x_before = chunk_xmins(["e1", "e2"])
        vx_before = xmins("document_versions", [v5a, v5b])
        dx_before = xmins("documents", [d5])
        c.execute("UPDATE document_sync_jobs SET statut='SUCCESS' WHERE id=%s", (j5,))
        check("E1-e replay SUCCESS : aucune ecriture redondante",
              chunk_xmins(["e1", "e2"]) == x_before
              and xmins("document_versions", [v5a, v5b]) == vx_before
              and xmins("documents", [d5]) == dx_before)

        # --- E2. Job DELETE niveau version -> SUCCESS (P1) ---
        d6 = mkdoc()
        v6a, v6b = mkver(d6, 1), mkver(d6, 2)
        mkchunk("e3", v6a)
        mkchunk("e4", v6b)
        j6 = mkjob(vid=v6a)
        c.execute("UPDATE document_sync_jobs SET statut='SUCCESS', date_fin=now() WHERE id=%s", (j6,))
        check("E2-a seule la version cible -> SUPPRIME",
              version_statut(v6a) == "SUPPRIME" and version_statut(v6b) == "DISPONIBLE",
              f"cible={version_statut(v6a)} autre={version_statut(v6b)}")
        check("E2-b document parent inchange", doc_statut(d6) == "ACTIF")
        check("E2-c chunk cible DELETED, autre chunk ACTIF",
              chunk_statut("e3") == "DELETED" and chunk_statut("e4") == "ACTIVE")

        # --- F. Aucun chunk ACTIF orphelin hors corpus historique ---
        orphans = {r[0] for r in c.execute(
            "SELECT chunk_id FROM rag_chunks WHERE statut='ACTIVE' AND document_version_id IS NULL"
        )}
        check("F1 aucun chunk ACTIF orphelin hors 58 historiques",
              orphans == set(legacy), f"inattendus={sorted(orphans - set(legacy))}")

        # --- G. Recuperation des jobs bloques ---
        old = "now() - interval '2 hours'"
        r1, r2, r3, r4 = (mkjob(statut="RUNNING", tentatives=0),
                          mkjob(statut="RUNNING", tentatives=3),
                          mkjob(statut="RUNNING", tentatives=0),
                          mkjob(statut="PENDING", tentatives=0))
        for j in (r1, r2, r4):
            c.execute(f"UPDATE document_sync_jobs SET date_creation={old} WHERE id=%s", (j,))
        c.execute("UPDATE document_sync_jobs SET date_heartbeat=now() WHERE id=%s", (r3,))
        n = c.execute("SELECT smartcampus_recover_stale_sync_jobs(interval '1 hour')").fetchone()[0]
        st = {r[0]: r[1:] for r in c.execute(
            """SELECT id, statut::text, tentatives, derniere_erreur, date_fin
               FROM document_sync_jobs WHERE id IN (%s,%s,%s,%s)""", (r1, r2, r3, r4)
        )}
        check("G1 retour = 2 jobs traites", n == 2, f"n={n}")
        check("G2 RUNNING<max -> FAILED/WORKER_TIMEOUT/tentatives+1",
              st[r1][0] == "FAILED" and st[r1][1] == 1 and st[r1][2] == "WORKER_TIMEOUT" and st[r1][3] is not None)
        check("G3 RUNNING>=max -> CANCELLED/MAX_ATTEMPTS_EXCEEDED",
              st[r2][0] == "CANCELLED" and st[r2][2] == "MAX_ATTEMPTS_EXCEEDED")
        check("G4 RUNNING recent et PENDING intacts",
              st[r3][0] == "RUNNING" and st[r4][0] == "PENDING")

        # --- H. Contraintes ---
        dd = mkdoc()
        vv = mkver(dd, 1)
        violations = 0
        try:
            mkjob(did=dd, vid=vv)
        except CheckViolation:
            violations += 1
        try:
            c.execute("""INSERT INTO document_sync_jobs
                         (id,document_id,operation,tentatives,max_tentatives,date_creation)
                         VALUES (%s,%s,'ADD',4,3,now())""", (uuid.uuid4(), dd))
        except CheckViolation:
            violations += 1
        mkjob(did=dd)
        try:
            mkjob(did=dd)
        except UniqueViolation:
            violations += 1
        check("H1 CHECK cible/tentatives + index partiel document", violations == 3,
              f"violations={violations}")

    except Exception as exc:  # pragma: no cover - diagnostic du harness
        check("EXECUTION DU HARNESS", False, str(exc).encode("ascii", "replace").decode()[:400])
        raise
    finally:
        if conn:
            conn.close()
        admin.execute(f"DROP DATABASE IF EXISTS {db}")
        admin.close()
        print(f"BASE ISOLEE SUPPRIMEE : {db}")

    passed = sum(1 for _, s, _ in RESULTS if s == "PASS")
    failed = len(RESULTS) - passed
    print(f"\nRESULTAT : {passed} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
