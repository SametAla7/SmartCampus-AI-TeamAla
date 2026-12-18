-- Migration 0003 (DOWN) - Structure academique
-- Destructif : supprime les tables de la structure academique. A n'executer qu'avec autorisation explicite.

BEGIN;

DO $$
BEGIN
    IF current_setting('smartcampus.allow_destructive_rollback', true) IS DISTINCT FROM '1' THEN
        RAISE EXCEPTION 'Rollback destructif bloque. Definir smartcampus.allow_destructive_rollback=1 explicitement.';
    END IF;
END $$;

DROP TABLE IF EXISTS conditions_admission;
DROP TABLE IF EXISTS matieres;
DROP TABLE IF EXISTS programmes_pedagogiques;
DROP TABLE IF EXISTS specialites;

DELETE FROM schema_migrations WHERE version = '0003';

COMMIT;
