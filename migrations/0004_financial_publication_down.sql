-- Migration 0004 (DOWN) - Frais de scolarite / modalites / publication conditions d'admission
-- Destructif : supprime les nouvelles tables et les colonnes ajoutees. A n'executer qu'avec autorisation explicite.

BEGIN;

DO $$
BEGIN
    IF current_setting('smartcampus.allow_destructive_rollback', true) IS DISTINCT FROM '1' THEN
        RAISE EXCEPTION 'Rollback destructif bloque. Definir smartcampus.allow_destructive_rollback=1 explicitement.';
    END IF;
END $$;

DROP TABLE IF EXISTS modalites_paiement_echeances;
DROP TABLE IF EXISTS modalites_paiement;
DROP TABLE IF EXISTS frais_scolarite;

ALTER TABLE conditions_admission DROP CONSTRAINT IF EXISTS ck_conditions_admission_valid_period;
ALTER TABLE conditions_admission DROP CONSTRAINT IF EXISTS ck_conditions_admission_statut;
DROP INDEX IF EXISTS ix_conditions_admission_valid_until;
DROP INDEX IF EXISTS ix_conditions_admission_valid_from;
DROP INDEX IF EXISTS ix_conditions_admission_published_by_id;
DROP INDEX IF EXISTS ix_conditions_admission_statut;
ALTER TABLE conditions_admission DROP COLUMN IF EXISTS published_by_id;
ALTER TABLE conditions_admission DROP COLUMN IF EXISTS published_at;
ALTER TABLE conditions_admission DROP COLUMN IF EXISTS valid_until;
ALTER TABLE conditions_admission DROP COLUMN IF EXISTS valid_from;
ALTER TABLE conditions_admission DROP COLUMN IF EXISTS statut;
ALTER TABLE conditions_admission DROP COLUMN IF EXISTS documents_demandes;
ALTER TABLE conditions_admission DROP COLUMN IF EXISTS niveau_requis;

DELETE FROM schema_migrations WHERE version = '0004';

COMMIT;
