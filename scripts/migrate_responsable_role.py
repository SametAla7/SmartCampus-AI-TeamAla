"""Migrate legacy staff roles and candidature assignments to RESPONSABLE.

Run once before deploying the new application version:
    python scripts/migrate_responsable_role.py

The script uses the project's DATABASE_URL configuration and requires PostgreSQL.
It preserves user IDs, candidature assignment IDs, and decision history.
"""

import sys
from pathlib import Path

# Running ``python scripts/migrate_responsable_role.py`` sets sys.path[0] to
# scripts/, so add the repository root before importing the application.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import inspect, text

from app.db.session import engine


LEGACY_ROLES = ("RESPONSABLE_ACADEMIQUE", "RESPONSABLE_ENTRETIEN", "DIRECTION")


def main() -> None:
    if engine.dialect.name != "postgresql":
        raise SystemExit("This migration requires PostgreSQL.")

    with engine.begin() as connection:
        inspector = inspect(connection)
        columns = {column["name"] for column in inspector.get_columns("candidatures")}
        if "responsable_academique_id" in columns and "responsable_id" not in columns:
            connection.execute(text(
                "ALTER TABLE candidatures RENAME COLUMN responsable_academique_id TO responsable_id"
            ))

        enum_type = connection.execute(text(
            "SELECT t.typname FROM pg_type t "
            "JOIN pg_attribute a ON a.atttypid = t.oid "
            "JOIN pg_class c ON c.oid = a.attrelid "
            "WHERE c.relname = 'users' AND a.attname = 'role' AND NOT a.attisdropped"
        )).scalar_one_or_none()

        if enum_type is None:
            raise SystemExit("Could not locate the users.role enum type.")

        labels = set(connection.execute(text(
            "SELECT e.enumlabel FROM pg_enum e "
            "JOIN pg_type t ON t.oid = e.enumtypid WHERE t.typname = :type_name"
        ), {"type_name": enum_type}).scalars())

        if not set(LEGACY_ROLES).intersection(labels):
            print("Role enum already migrated; candidature column checked.")
            return

        # SQL identifiers are taken from PostgreSQL catalog metadata, not user input.
        if enum_type != "user_role":
            raise SystemExit(f"Unexpected role enum name {enum_type!r}; review migration before proceeding.")

        column_info = next(column for column in inspector.get_columns("users") if column["name"] == "role")
        had_default = column_info.get("default") is not None
        connection.execute(text("ALTER TABLE users ALTER COLUMN role DROP DEFAULT"))
        connection.execute(text("ALTER TYPE user_role RENAME TO user_role_legacy"))
        connection.execute(text("CREATE TYPE user_role AS ENUM ('CANDIDAT', 'RESPONSABLE', 'ADMINISTRATEUR')"))
        connection.execute(text(
            "ALTER TABLE users ALTER COLUMN role TYPE user_role USING "
            "(CASE role::text "
            "WHEN 'RESPONSABLE_ACADEMIQUE' THEN 'RESPONSABLE' "
            "WHEN 'RESPONSABLE_ENTRETIEN' THEN 'RESPONSABLE' "
            "WHEN 'DIRECTION' THEN 'RESPONSABLE' "
            "ELSE role::text END)::user_role"
        ))
        connection.execute(text("DROP TYPE user_role_legacy"))
        if had_default:
            connection.execute(text("ALTER TABLE users ALTER COLUMN role SET DEFAULT 'CANDIDAT'::user_role"))
        print("Legacy staff accounts and candidature assignments migrated to RESPONSABLE.")


if __name__ == "__main__":
    main()
