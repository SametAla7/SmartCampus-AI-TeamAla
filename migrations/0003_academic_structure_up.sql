-- Migration 0003 (UP) - Structure academique (specialites, programmes, matieres, conditions)
-- A executer manuellement sur PostgreSQL (Prisma heberge). Aucun DROP/DELETE/TRUNCATE.

BEGIN;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    notes TEXT
);

INSERT INTO schema_migrations (version, name, notes)
VALUES (
    '0003',
    'academic_structure',
    'Ajoute les tables specialites, programmes_pedagogiques, matieres, conditions_admission.'
)
ON CONFLICT (version) DO NOTHING;

CREATE TABLE IF NOT EXISTS specialites (
    id UUID PRIMARY KEY,
    nom VARCHAR(150) NOT NULL,
    code VARCHAR(50),
    description TEXT,
    formation_id UUID NOT NULL REFERENCES parcours(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_specialites_nom ON specialites (nom);
CREATE INDEX IF NOT EXISTS ix_specialites_code ON specialites (code);
CREATE INDEX IF NOT EXISTS ix_specialites_formation_id ON specialites (formation_id);

CREATE TABLE IF NOT EXISTS programmes_pedagogiques (
    id UUID PRIMARY KEY,
    titre VARCHAR(200) NOT NULL,
    description TEXT,
    niveau VARCHAR(100),
    formation_id UUID NOT NULL REFERENCES parcours(id) ON DELETE CASCADE,
    specialite_id UUID REFERENCES specialites(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS ix_programmes_pedagogiques_titre ON programmes_pedagogiques (titre);
CREATE INDEX IF NOT EXISTS ix_programmes_pedagogiques_niveau ON programmes_pedagogiques (niveau);
CREATE INDEX IF NOT EXISTS ix_programmes_pedagogiques_formation_id ON programmes_pedagogiques (formation_id);
CREATE INDEX IF NOT EXISTS ix_programmes_pedagogiques_specialite_id ON programmes_pedagogiques (specialite_id);

CREATE TABLE IF NOT EXISTS matieres (
    id UUID PRIMARY KEY,
    nom VARCHAR(200) NOT NULL,
    code VARCHAR(50),
    description TEXT,
    credits DOUBLE PRECISION,
    semestre INTEGER,
    programme_id UUID NOT NULL REFERENCES programmes_pedagogiques(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_matieres_nom ON matieres (nom);
CREATE INDEX IF NOT EXISTS ix_matieres_code ON matieres (code);
CREATE INDEX IF NOT EXISTS ix_matieres_programme_id ON matieres (programme_id);

CREATE TABLE IF NOT EXISTS conditions_admission (
    id UUID PRIMARY KEY,
    titre VARCHAR(200) NOT NULL,
    description TEXT,
    type_condition VARCHAR(100),
    formation_id UUID NOT NULL REFERENCES parcours(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_conditions_admission_titre ON conditions_admission (titre);
CREATE INDEX IF NOT EXISTS ix_conditions_admission_type_condition ON conditions_admission (type_condition);
CREATE INDEX IF NOT EXISTS ix_conditions_admission_formation_id ON conditions_admission (formation_id);

COMMIT;
