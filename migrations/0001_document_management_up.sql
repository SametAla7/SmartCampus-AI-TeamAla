-- Migration 0001 (UP) corrigee - Gestion des documents, versions et suivi RAG
-- Cible : PostgreSQL Prisma heberge. Aucune ligne existante n'est supprimee ni
-- modifiee. La migration n'a PAS ete executee sur Prisma lors de cette revue.
--
-- Corrections appliquees : F-01, F-02 (doc), F-04, F-05, F-06, F-07, F-08, F-11.
-- Les objets sont crees dans le schema courant de la connexion (Prisma : public).

BEGIN;

-- 0. Schema cible et suivi des migrations (strategie Prisma-compatible).
SELECT set_config('search_path', current_schema(), true);

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    notes TEXT
);

INSERT INTO schema_migrations (version, name, notes)
VALUES (
    '0001',
    'document_management',
    'Objets geres par SQLAlchemy ; voir migrations/README.md pour la coexistence avec Prisma Migrate.'
)
ON CONFLICT (version) DO NOTHING;

-- 1. Types ENUM : garde qualifiee par schema (F-07).
DO $$
DECLARE
    v_schema TEXT := current_schema();
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_type t
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE t.typname = 'document_statut' AND n.nspname = v_schema
    ) THEN
        CREATE TYPE document_statut AS ENUM ('ACTIF', 'ARCHIVE', 'SUPPRIME');
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_type t
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE t.typname = 'document_version_statut' AND n.nspname = v_schema
    ) THEN
        CREATE TYPE document_version_statut AS ENUM ('DISPONIBLE', 'ARCHIVE', 'SUPPRIME');
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_type t
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE t.typname = 'sync_operation' AND n.nspname = v_schema
    ) THEN
        CREATE TYPE sync_operation AS ENUM ('ADD', 'UPDATE', 'DELETE');
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_type t
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE t.typname = 'sync_statut' AND n.nspname = v_schema
    ) THEN
        CREATE TYPE sync_statut AS ENUM ('PENDING', 'RUNNING', 'SUCCESS', 'FAILED', 'CANCELLED');
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_type t
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE t.typname = 'rag_chunk_statut' AND n.nspname = v_schema
    ) THEN
        CREATE TYPE rag_chunk_statut AS ENUM ('ACTIVE', 'STALE', 'DELETED');
    END IF;
END $$;

-- 2. Extension de `documents` (additive).
ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS statut document_statut NOT NULL DEFAULT 'ACTIF',
    ADD COLUMN IF NOT EXISTS version_courante INTEGER NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS hash_sha256 CHAR(64),
    ADD COLUMN IF NOT EXISTS date_modification TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS ajoute_par_id UUID REFERENCES users(id) ON DELETE SET NULL;

-- F-06 : date_ajout est TIMESTAMP (naive) en base, TIMESTAMPTZ dans le modele.
-- La table documents est vide (0 ligne) : l'elargissement est sans risque.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = 'documents'
          AND column_name = 'date_ajout'
          AND data_type = 'timestamp without time zone'
    ) THEN
        ALTER TABLE documents
            ALTER COLUMN date_ajout TYPE TIMESTAMPTZ
            USING date_ajout AT TIME ZONE 'UTC';
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_documents_version_courante') THEN
        ALTER TABLE documents ADD CONSTRAINT ck_documents_version_courante CHECK (version_courante > 0);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS ix_documents_candidature_statut ON documents (candidature_id, statut);

-- 3. `document_versions` : CHECK nommes comme dans le modele (F-06).
CREATE TABLE IF NOT EXISTS document_versions (
    id UUID PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    numero INTEGER NOT NULL CONSTRAINT ck_document_versions_numero CHECK (numero > 0),
    storage_key VARCHAR(500) NOT NULL UNIQUE,
    nom_original VARCHAR(255) NOT NULL,
    type_mime VARCHAR(100) NOT NULL,
    taille_octets INTEGER NOT NULL CONSTRAINT ck_document_versions_taille CHECK (taille_octets > 0),
    hash_sha256 CHAR(64) NOT NULL,
    statut document_version_statut NOT NULL DEFAULT 'DISPONIBLE',
    cree_par_id UUID REFERENCES users(id) ON DELETE SET NULL,
    date_creation TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_document_versions_document_numero UNIQUE (document_id, numero)
);
CREATE INDEX IF NOT EXISTS ix_document_versions_document_id ON document_versions (document_id);

-- 4. `document_sync_jobs` (F-04, F-05, F-06)
--    - cible optionnelle : version OU document (jamais les deux a la creation) ;
--    - ON DELETE SET NULL pour conserver l'historique des jobs DELETE ;
--    - date_heartbeat + fonction de recuperation des RUNNING bloques.
CREATE TABLE IF NOT EXISTS document_sync_jobs (
    id UUID PRIMARY KEY,
    document_id UUID REFERENCES documents(id) ON DELETE SET NULL,
    document_version_id UUID REFERENCES document_versions(id) ON DELETE SET NULL,
    operation sync_operation NOT NULL,
    statut sync_statut NOT NULL DEFAULT 'PENDING',
    tentatives INTEGER NOT NULL DEFAULT 0,
    max_tentatives INTEGER NOT NULL DEFAULT 3,
    derniere_erreur TEXT,
    demande_par_id UUID REFERENCES users(id) ON DELETE SET NULL,
    date_creation TIMESTAMPTZ NOT NULL DEFAULT now(),
    date_debut TIMESTAMPTZ,
    date_fin TIMESTAMPTZ,
    date_heartbeat TIMESTAMPTZ,
    CONSTRAINT ck_sync_jobs_tentatives CHECK (tentatives >= 0),
    CONSTRAINT ck_sync_jobs_max_tentatives CHECK (max_tentatives >= 0),
    CONSTRAINT ck_sync_jobs_tentatives_max CHECK (tentatives <= max_tentatives),
    CONSTRAINT ck_sync_jobs_dates CHECK (date_fin IS NULL OR date_debut IS NULL OR date_fin >= date_debut),
    CONSTRAINT ck_sync_job_target CHECK (document_id IS NULL OR document_version_id IS NULL)
);
CREATE INDEX IF NOT EXISTS ix_document_sync_jobs_document_id ON document_sync_jobs (document_id);
CREATE INDEX IF NOT EXISTS ix_document_sync_jobs_document_version_id ON document_sync_jobs (document_version_id);
CREATE INDEX IF NOT EXISTS ix_sync_jobs_statut_date ON document_sync_jobs (statut, date_creation);
CREATE UNIQUE INDEX IF NOT EXISTS uq_sync_job_active
    ON document_sync_jobs (document_version_id)
    WHERE statut IN ('PENDING', 'RUNNING');
CREATE UNIQUE INDEX IF NOT EXISTS uq_sync_job_active_document
    ON document_sync_jobs (document_id)
    WHERE statut IN ('PENDING', 'RUNNING');

-- 5. Extension de `rag_chunks` : 58 lignes et index HNSW/GIN existants intacts.
--    embedding reste vector(768) : aucun ALTER sur cette colonne.
ALTER TABLE rag_chunks
    ADD COLUMN IF NOT EXISTS document_version_id UUID REFERENCES document_versions(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS sync_job_id UUID REFERENCES document_sync_jobs(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS statut rag_chunk_statut NOT NULL DEFAULT 'ACTIVE',
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS ix_rag_chunks_document_version_id ON rag_chunks (document_version_id);
CREATE INDEX IF NOT EXISTS ix_rag_chunks_sync_job_id ON rag_chunks (sync_job_id);
CREATE INDEX IF NOT EXISTS ix_rag_chunks_active
    ON rag_chunks (document_version_id) WHERE statut = 'ACTIVE';

-- 6. Suppression des vecteurs de toutes les versions (F-01)
--    Les triggers ne ciblent que les chunks lie a une version ; les 58 lignes
--    historiques (document_version_id IS NULL) ne sont jamais touches.
--    P1 : la suppression logique d'un document entraine aussi celle de TOUTES
--    ses versions ; un job DELETE au niveau document ou version suit la meme
--    regle. La logique est factorisee dans deux helpers partages par les
--    triggers : aucune boucle (seuls rag_chunks/document_versions sont ecrits)
--    et aucune ecriture redondante (gardes WHERE statut <> ...).

CREATE OR REPLACE FUNCTION smartcampus_soft_delete_document(p_document_id UUID)
RETURNS void LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
    -- Ordre volontaire : chunks d'abord. Le trigger sur document_versions ne
    -- trouve alors plus aucun chunk a modifier (0 ligne mise a jour).
    UPDATE rag_chunks c
       SET statut = 'DELETED', updated_at = now()
      FROM document_versions v
     WHERE v.document_id = p_document_id
       AND c.document_version_id = v.id
       AND c.statut <> 'DELETED';

    UPDATE document_versions
       SET statut = 'SUPPRIME'
     WHERE document_id = p_document_id
       AND statut <> 'SUPPRIME';
END $$;

CREATE OR REPLACE FUNCTION smartcampus_soft_delete_version(p_version_id UUID)
RETURNS void LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
    UPDATE rag_chunks
       SET statut = 'DELETED', updated_at = now()
     WHERE document_version_id = p_version_id
       AND statut <> 'DELETED';

    UPDATE document_versions
       SET statut = 'SUPPRIME'
     WHERE id = p_version_id
       AND statut <> 'SUPPRIME';
END $$;

CREATE OR REPLACE FUNCTION smartcampus_mark_chunks_deleted_document()
RETURNS trigger LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
    -- Un UPDATE qui ne change pas le statut ne declenche aucune ecriture.
    IF NEW.statut = 'SUPPRIME' AND OLD.statut IS DISTINCT FROM NEW.statut THEN
        PERFORM smartcampus_soft_delete_document(NEW.id);
    END IF;
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION smartcampus_mark_chunks_deleted_document_bd()
RETURNS trigger LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
    -- Declenche avant la cascade ON DELETE vers document_versions.
    UPDATE rag_chunks c
       SET statut = 'DELETED', updated_at = now()
      FROM document_versions v
     WHERE v.document_id = OLD.id
       AND c.document_version_id = v.id
       AND c.statut <> 'DELETED';
    RETURN OLD;
END $$;

CREATE OR REPLACE FUNCTION smartcampus_mark_chunks_deleted_version()
RETURNS trigger LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
    IF NEW.statut = 'SUPPRIME' AND OLD.statut IS DISTINCT FROM NEW.statut THEN
        UPDATE rag_chunks
           SET statut = 'DELETED', updated_at = now()
         WHERE document_version_id = NEW.id
           AND statut <> 'DELETED';
    END IF;
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION smartcampus_mark_chunks_deleted_version_bd()
RETURNS trigger LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
    UPDATE rag_chunks
       SET statut = 'DELETED', updated_at = now()
     WHERE document_version_id = OLD.id
       AND statut <> 'DELETED';
    RETURN OLD;
END $$;

CREATE OR REPLACE FUNCTION smartcampus_mark_chunks_deleted_sync_job()
RETURNS trigger LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
    IF NEW.operation = 'DELETE'
       AND NEW.statut = 'SUCCESS'
       AND OLD.statut IS DISTINCT FROM NEW.statut THEN
        IF NEW.document_id IS NOT NULL THEN
            -- Job DELETE au niveau document : document, toutes ses versions
            -- et tous les chunks associes.
            UPDATE documents
               SET statut = 'SUPPRIME'
             WHERE id = NEW.document_id
               AND statut <> 'SUPPRIME';
            -- Filet de secours : le document etait peut-etre deja SUPPRIME.
            -- Les gardes des helpers rendent cet appel sans effet si le
            -- trigger documents a deja tout aligne.
            PERFORM smartcampus_soft_delete_document(NEW.document_id);
        ELSIF NEW.document_version_id IS NOT NULL THEN
            -- Job DELETE au niveau version : cette version et ses chunks
            -- seulement ; le document parent et les autres versions restent
            -- inchanges.
            UPDATE document_versions
               SET statut = 'SUPPRIME'
             WHERE id = NEW.document_version_id
               AND statut <> 'SUPPRIME';
            PERFORM smartcampus_soft_delete_version(NEW.document_version_id);
        END IF;
    END IF;
    RETURN NULL;
END $$;

DROP TRIGGER IF EXISTS trg_documents_ai_statut_chunks ON documents;
CREATE TRIGGER trg_documents_ai_statut_chunks
    AFTER UPDATE OF statut ON documents
    FOR EACH ROW EXECUTE FUNCTION smartcampus_mark_chunks_deleted_document();

DROP TRIGGER IF EXISTS trg_documents_bd_chunks ON documents;
CREATE TRIGGER trg_documents_bd_chunks
    BEFORE DELETE ON documents
    FOR EACH ROW EXECUTE FUNCTION smartcampus_mark_chunks_deleted_document_bd();

DROP TRIGGER IF EXISTS trg_document_versions_au_statut_chunks ON document_versions;
CREATE TRIGGER trg_document_versions_au_statut_chunks
    AFTER UPDATE OF statut ON document_versions
    FOR EACH ROW EXECUTE FUNCTION smartcampus_mark_chunks_deleted_version();

DROP TRIGGER IF EXISTS trg_document_versions_bd_chunks ON document_versions;
CREATE TRIGGER trg_document_versions_bd_chunks
    BEFORE DELETE ON document_versions
    FOR EACH ROW EXECUTE FUNCTION smartcampus_mark_chunks_deleted_version_bd();

DROP TRIGGER IF EXISTS trg_sync_jobs_au_delete_success_chunks ON document_sync_jobs;
CREATE TRIGGER trg_sync_jobs_au_delete_success_chunks
    AFTER UPDATE OF statut ON document_sync_jobs
    FOR EACH ROW EXECUTE FUNCTION smartcampus_mark_chunks_deleted_sync_job();

-- Dernier garde-fou : si le lien vers la version est retire (ON DELETE SET NULL
-- ou UPDATE manuel), un chunk encore ACTIF passe automatiquement en DELETED.
CREATE OR REPLACE FUNCTION smartcampus_rag_chunk_prevent_orphan()
RETURNS trigger LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
    IF OLD.document_version_id IS NOT NULL
       AND NEW.document_version_id IS NULL
       AND NEW.statut = 'ACTIVE' THEN
        NEW.statut := 'DELETED';
        NEW.updated_at := now();
    END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS trg_rag_chunks_bu_prevent_orphan ON rag_chunks;
CREATE TRIGGER trg_rag_chunks_bu_prevent_orphan
    BEFORE UPDATE OF document_version_id ON rag_chunks
    FOR EACH ROW EXECUTE FUNCTION smartcampus_rag_chunk_prevent_orphan();

-- 7. Recuperation des jobs RUNNING bloques (F-05). Utilitaire DB, pas un worker.
CREATE OR REPLACE FUNCTION smartcampus_recover_stale_sync_jobs(
    p_timeout INTERVAL DEFAULT INTERVAL '15 minutes'
) RETURNS INTEGER LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE
    v_recovered INTEGER := 0;
    v_count INTEGER;
BEGIN
    UPDATE document_sync_jobs
       SET statut = 'FAILED',
           derniere_erreur = 'WORKER_TIMEOUT',
           date_fin = now(),
           tentatives = LEAST(tentatives + 1, max_tentatives)
     WHERE statut = 'RUNNING'
       AND COALESCE(date_heartbeat, date_debut, date_creation) < now() - p_timeout
       AND tentatives < max_tentatives;
    GET DIAGNOSTICS v_count = ROW_COUNT;
    v_recovered := v_recovered + v_count;

    UPDATE document_sync_jobs
       SET statut = 'CANCELLED',
           derniere_erreur = 'MAX_ATTEMPTS_EXCEEDED',
           date_fin = now()
     WHERE statut = 'RUNNING'
       AND COALESCE(date_heartbeat, date_debut, date_creation) < now() - p_timeout
       AND tentatives >= max_tentatives;
    GET DIAGNOSTICS v_count = ROW_COUNT;
    v_recovered := v_recovered + v_count;

    RETURN v_recovered;
END $$;

-- 8. Controle non bloquant : le nombre de chunks historiques doit rester >= 58.
DO $$
DECLARE
    v_count INTEGER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM rag_chunks;
    RAISE NOTICE 'rag_chunks: % ligne(s) apres migration (attendu : 58 sur la base cible)', v_count;
    IF v_count < 58 THEN
        RAISE WARNING 'rag_chunks contient moins de 58 lignes : verifier la cible de la migration';
    END IF;
END $$;

COMMIT;

-- Verifications en lecture seule (a faire apres application) :
--   SELECT COUNT(*) FROM rag_chunks;                       -- doit rester 58
--   SELECT indexname, indexdef FROM pg_indexes
--    WHERE tablename = 'rag_chunks' ORDER BY indexname;    -- HNSW + GIN presents
--   SELECT version, applied_at FROM schema_migrations ORDER BY version;
