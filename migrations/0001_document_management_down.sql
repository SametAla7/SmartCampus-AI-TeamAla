-- Migration 0001 (DOWN) - RESTAURATION DESTRUCTIVE : NON REVERSIBLE
--
-- ATTENTION : ce script ne restaure PAS l'etat initial. Il SUPPRIME definitivement
-- les versions, l'historique des jobs et toutes les colonnes ajoutees. Les statuts
-- DELETED/STALE attribues aux chunks deriveds sont perdus avec la colonne statut.
-- Les 58 lignes historiques de rag_chunks et les index HNSW/GIN ne sont pas touches.
--
-- Conditions obligatoires avant execution :
--   1. Sauvegarde complete (pg_dump) verifiee ;
--   2. Arret de l'application et des workers (aucune ecriture concurrente) ;
--   3. Rollback du code applicatif dans le meme deploiement ;
--   4. Activation explicite du garde-fou :
--        SET smartcampus.allow_destructive_rollback = '1';
--
-- Sans ce parametre, le script leve une exception et ne modifie rien.

BEGIN;

SELECT set_config('search_path', current_schema(), true);

DO $$
BEGIN
    IF current_setting('smartcampus.allow_destructive_rollback', true) IS DISTINCT FROM '1' THEN
        RAISE EXCEPTION
            'Rollback 0001 refuse : definir smartcampus.allow_destructive_rollback = 1 apres sauvegarde';
    END IF;
END $$;

-- 1. Triggers et fonctions (avant toute suppression de colonne).
--    Les helpers de suppression logique ajoutes par la correction P1 sont
--    supprimes ici ; signatures identiques a celles du UP.
DROP TRIGGER IF EXISTS trg_documents_ai_statut_chunks ON documents;
DROP TRIGGER IF EXISTS trg_documents_bd_chunks ON documents;
DROP TRIGGER IF EXISTS trg_document_versions_au_statut_chunks ON document_versions;
DROP TRIGGER IF EXISTS trg_document_versions_bd_chunks ON document_versions;
DROP TRIGGER IF EXISTS trg_sync_jobs_au_delete_success_chunks ON document_sync_jobs;
DROP TRIGGER IF EXISTS trg_rag_chunks_bu_prevent_orphan ON rag_chunks;

DROP FUNCTION IF EXISTS smartcampus_rag_chunk_prevent_orphan();
DROP FUNCTION IF EXISTS smartcampus_soft_delete_document(uuid);
DROP FUNCTION IF EXISTS smartcampus_soft_delete_version(uuid);
DROP FUNCTION IF EXISTS smartcampus_mark_chunks_deleted_document();
DROP FUNCTION IF EXISTS smartcampus_mark_chunks_deleted_document_bd();
DROP FUNCTION IF EXISTS smartcampus_mark_chunks_deleted_version();
DROP FUNCTION IF EXISTS smartcampus_mark_chunks_deleted_version_bd();
DROP FUNCTION IF EXISTS smartcampus_mark_chunks_deleted_sync_job();
DROP FUNCTION IF EXISTS smartcampus_recover_stale_sync_jobs(interval);

-- 2. Index de rag_chunks crees par la migration 0001 (HNSW/GIN jamais touches).
DROP INDEX IF EXISTS ix_rag_chunks_active;
DROP INDEX IF EXISTS ix_rag_chunks_sync_job_id;
DROP INDEX IF EXISTS ix_rag_chunks_document_version_id;

ALTER TABLE rag_chunks
    DROP COLUMN IF EXISTS updated_at,
    DROP COLUMN IF EXISTS statut,
    DROP COLUMN IF EXISTS sync_job_id,
    DROP COLUMN IF EXISTS document_version_id;

-- 3. Tables creees par la migration (aucune CASCADE aveugle).
DROP TABLE IF EXISTS document_sync_jobs;
DROP TABLE IF EXISTS document_versions;

-- 4. Ajouts sur `documents`.
DROP INDEX IF EXISTS ix_documents_candidature_statut;

ALTER TABLE documents
    DROP COLUMN IF EXISTS ajoute_par_id,
    DROP COLUMN IF EXISTS date_modification,
    DROP COLUMN IF EXISTS hash_sha256,
    DROP COLUMN IF EXISTS version_courante,
    DROP COLUMN IF EXISTS statut;

-- 5. Type de date_ajout restaure (table vide au moment de la conception).
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = 'documents'
          AND column_name = 'date_ajout'
          AND data_type = 'timestamp with time zone'
    ) THEN
        ALTER TABLE documents
            ALTER COLUMN date_ajout TYPE TIMESTAMP
            USING date_ajout AT TIME ZONE 'UTC';
    END IF;
END $$;

-- 6. Types ENUM crees par la migration.
DROP TYPE IF EXISTS rag_chunk_statut;
DROP TYPE IF EXISTS sync_statut;
DROP TYPE IF EXISTS sync_operation;
DROP TYPE IF EXISTS document_version_statut;
DROP TYPE IF EXISTS document_statut;

-- 7. Suivi : la table schema_migrations est conservee pour les migrations futures.
DELETE FROM schema_migrations WHERE version = '0001';

DO $$
DECLARE
    v_count INTEGER;
BEGIN
    SELECT COUNT(*) INTO v_count FROM rag_chunks;
    RAISE NOTICE 'Rollback 0001 termine (destructif). rag_chunks: % ligne(s) - doit rester 58.', v_count;
END $$;

COMMIT;
