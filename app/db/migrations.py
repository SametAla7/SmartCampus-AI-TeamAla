"""Small idempotent PostgreSQL migrations for this repository's existing schema."""

from sqlalchemy import Engine, inspect, text


def ensure_document_catalog_schema(database_engine: Engine) -> None:
    """Apply additive document-catalog columns to the already-populated database."""
    if database_engine.dialect.name != "postgresql":
        return
    inspector = inspect(database_engine)
    if not inspector.has_table("documents") or not inspector.has_table("document_versions"):
        return  # A new database gets the current model schema from metadata.create_all().

    statements = (
        "ALTER TABLE documents ALTER COLUMN candidature_id DROP NOT NULL",
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS titre VARCHAR(255)",
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS categorie VARCHAR(80)",
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS institution VARCHAR(10)",
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS parcours_id UUID REFERENCES parcours(id) ON DELETE SET NULL",
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS statut_publication VARCHAR(20) NOT NULL DEFAULT 'BROUILLON'",
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS date_publication TIMESTAMPTZ",
        "UPDATE documents SET statut_publication = 'RETIRE' WHERE candidature_id IS NULL AND statut = 'SUPPRIME'",
        "UPDATE documents SET statut_publication = 'PUBLIE', date_publication = COALESCE(date_publication, date_ajout) WHERE candidature_id IS NULL AND statut = 'ACTIF' AND statut_publication = 'BROUILLON' AND version_courante > 1",
        "ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS etat_extraction VARCHAR(20) NOT NULL DEFAULT 'EN_ATTENTE'",
        "ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS message_extraction TEXT",
        """DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_documents_statut_publication') THEN
                ALTER TABLE documents ADD CONSTRAINT ck_documents_statut_publication
                    CHECK (statut_publication IN ('BROUILLON', 'PUBLIE', 'RETIRE'));
            END IF;
        END $$""",
        "CREATE INDEX IF NOT EXISTS ix_documents_knowledge_publication ON documents (institution, statut_publication, statut) WHERE candidature_id IS NULL",
        """CREATE TABLE IF NOT EXISTS document_audit_events (
            id UUID PRIMARY KEY,
            document_id UUID REFERENCES documents(id) ON DELETE SET NULL,
            document_version_id UUID REFERENCES document_versions(id) ON DELETE SET NULL,
            acteur_id UUID REFERENCES users(id) ON DELETE SET NULL,
            action VARCHAR(30) NOT NULL,
            details JSONB NOT NULL DEFAULT '{}'::jsonb,
            date_creation TIMESTAMPTZ NOT NULL DEFAULT now()
        )""",
        "CREATE INDEX IF NOT EXISTS ix_document_audit_events_document_date ON document_audit_events (document_id, date_creation DESC)",
    )
    with database_engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
        connection.execute(
            text(
                """CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    notes TEXT
                )"""
            )
        )
        connection.execute(
            text(
                """INSERT INTO schema_migrations (version, name, applied_at, notes)
                   VALUES ('0002', 'document_catalog_pipeline', now(),
                           'Institutional metadata, extraction state and immutable audit events')
                   ON CONFLICT (version) DO NOTHING"""
            )
        )
