-- Migration 0004 (UP) - Frais de scolarite, modalites de paiement, publication/validite conditions d'admission
-- A executer manuellement sur PostgreSQL. Aucune suppression/modification destructive de donnees.

BEGIN;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    notes TEXT
);

INSERT INTO schema_migrations (version, name, notes)
VALUES (
    '0004',
    'financial_publication',
    'Ajoute frais_scolarite, modalites_paiement, echeances et champs de publication/validite sur conditions_admission.'
)
ON CONFLICT (version) DO NOTHING;

-- Extension conditions_admission (table creee par 0002)
ALTER TABLE conditions_admission ADD COLUMN IF NOT EXISTS niveau_requis VARCHAR(200);
ALTER TABLE conditions_admission ADD COLUMN IF NOT EXISTS documents_demandes TEXT;
ALTER TABLE conditions_admission ADD COLUMN IF NOT EXISTS statut VARCHAR(20) NOT NULL DEFAULT 'DRAFT';
ALTER TABLE conditions_admission ADD COLUMN IF NOT EXISTS valid_from TIMESTAMPTZ;
ALTER TABLE conditions_admission ADD COLUMN IF NOT EXISTS valid_until TIMESTAMPTZ;
ALTER TABLE conditions_admission ADD COLUMN IF NOT EXISTS published_at TIMESTAMPTZ;
ALTER TABLE conditions_admission ADD COLUMN IF NOT EXISTS published_by_id UUID REFERENCES users(id) ON DELETE SET NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'ck_conditions_admission_statut'
    ) THEN
        ALTER TABLE conditions_admission
            ADD CONSTRAINT ck_conditions_admission_statut
            CHECK (statut IN ('DRAFT', 'PUBLISHED', 'ARCHIVED'));
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'ck_conditions_admission_valid_period'
    ) THEN
        ALTER TABLE conditions_admission
            ADD CONSTRAINT ck_conditions_admission_valid_period
            CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS ix_conditions_admission_statut ON conditions_admission (statut);
CREATE INDEX IF NOT EXISTS ix_conditions_admission_published_by_id ON conditions_admission (published_by_id);
CREATE INDEX IF NOT EXISTS ix_conditions_admission_valid_from ON conditions_admission (valid_from);
CREATE INDEX IF NOT EXISTS ix_conditions_admission_valid_until ON conditions_admission (valid_until);

-- Frais de scolarite
CREATE TABLE IF NOT EXISTS frais_scolarite (
    id UUID PRIMARY KEY,
    formation_id UUID NOT NULL REFERENCES parcours(id) ON DELETE CASCADE,
    montant DOUBLE PRECISION NOT NULL,
    devise VARCHAR(10) NOT NULL DEFAULT 'TND',
    annee_universitaire VARCHAR(20) NOT NULL,
    description TEXT,
    statut VARCHAR(20) NOT NULL DEFAULT 'DRAFT',
    valid_from TIMESTAMPTZ,
    valid_until TIMESTAMPTZ,
    published_at TIMESTAMPTZ,
    published_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
    CONSTRAINT ck_frais_scolarite_statut CHECK (statut IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')),
    CONSTRAINT ck_frais_scolarite_montant_positive CHECK (montant > 0),
    CONSTRAINT ck_frais_scolarite_valid_period CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from)
);
CREATE INDEX IF NOT EXISTS ix_frais_scolarite_formation_id ON frais_scolarite (formation_id);
CREATE INDEX IF NOT EXISTS ix_frais_scolarite_annee_universitaire ON frais_scolarite (annee_universitaire);
CREATE INDEX IF NOT EXISTS ix_frais_scolarite_statut ON frais_scolarite (statut);
CREATE INDEX IF NOT EXISTS ix_frais_scolarite_published_by_id ON frais_scolarite (published_by_id);

-- Modalites de paiement
CREATE TABLE IF NOT EXISTS modalites_paiement (
    id UUID PRIMARY KEY,
    formation_id UUID NOT NULL REFERENCES parcours(id) ON DELETE CASCADE,
    frais_scolarite_id UUID REFERENCES frais_scolarite(id) ON DELETE CASCADE,
    type_paiement VARCHAR(100) NOT NULL,
    nombre_tranches INTEGER NOT NULL DEFAULT 1,
    description TEXT,
    statut VARCHAR(20) NOT NULL DEFAULT 'DRAFT',
    valid_from TIMESTAMPTZ,
    valid_until TIMESTAMPTZ,
    published_at TIMESTAMPTZ,
    published_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
    CONSTRAINT ck_modalites_paiement_statut CHECK (statut IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')),
    CONSTRAINT ck_modalites_paiement_nombre_tranches CHECK (nombre_tranches >= 1),
    CONSTRAINT ck_modalites_paiement_valid_period CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from)
);
CREATE INDEX IF NOT EXISTS ix_modalites_paiement_formation_id ON modalites_paiement (formation_id);
CREATE INDEX IF NOT EXISTS ix_modalites_paiement_frais_scolarite_id ON modalites_paiement (frais_scolarite_id);
CREATE INDEX IF NOT EXISTS ix_modalites_paiement_type_paiement ON modalites_paiement (type_paiement);
CREATE INDEX IF NOT EXISTS ix_modalites_paiement_statut ON modalites_paiement (statut);
CREATE INDEX IF NOT EXISTS ix_modalites_paiement_published_by_id ON modalites_paiement (published_by_id);

-- Echeances / tranches
CREATE TABLE IF NOT EXISTS modalites_paiement_echeances (
    id UUID PRIMARY KEY,
    modalite_id UUID NOT NULL REFERENCES modalites_paiement(id) ON DELETE CASCADE,
    numero INTEGER NOT NULL,
    montant DOUBLE PRECISION,
    pourcentage DOUBLE PRECISION,
    date_limite TIMESTAMPTZ,
    description VARCHAR(255),
    CONSTRAINT ck_modalites_paiement_echeances_numero CHECK (numero >= 1),
    CONSTRAINT ck_modalites_paiement_echeances_montant CHECK (montant IS NULL OR montant >= 0),
    CONSTRAINT ck_modalites_paiement_echeances_pourcentage CHECK (pourcentage IS NULL OR (pourcentage >= 0 AND pourcentage <= 100)),
    CONSTRAINT uq_modalites_paiement_echeances_modalite_numero UNIQUE (modalite_id, numero)
);
CREATE INDEX IF NOT EXISTS ix_modalites_paiement_echeances_modalite_id ON modalites_paiement_echeances (modalite_id);

COMMIT;
