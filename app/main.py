"""Point d'entree de l'application SmartCampus AI."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, inspect, text

from app.api import admin, agent, auth, candidatures, conversations, dashboard, documents, entretien_intelligent, entretiens, equivalences, oauth, parcours, users
from app.core.config import settings
from app.core.errors import APIError
from app.db.base import Base
from app.db.session import db_diagnostics, engine

logger = logging.getLogger("smartcampus")


@asynccontextmanager
async def lifespan(app: FastAPI):
    diag = db_diagnostics()
    # Safe diagnostic only (no credentials/URL/password).
    logger.info(
        "DB startup: type=%s host=%s database=%s status=%s",
        diag.get("type"), diag.get("host"), diag.get("database"), diag.get("status"),
    )
    print(
        f"[SmartCampus DB] type={diag.get('type')} host={diag.get('host')} "
        f"database={diag.get('database')} status={diag.get('status')}",
        flush=True,
    )
    if str(diag.get("status", "")).startswith("error"):
        raise RuntimeError(
            "Echec de connexion a la base de donnees au demarrage "
            f"(type={diag.get('type')} host={diag.get('host')} database={diag.get('database')}). "
            "Verifiez DATABASE_URL/DATABASE_URL_DIRECT dans le .env du projet, reseau et SSL."
        )
    # Migration additive for existing databases before SQLAlchemy creates new indexes.
    try:
        _ensure_user_auth_columns()
    except Exception as exc:
        raise RuntimeError("Echec de la mise a jour du schema utilisateur.") from exc
    try:
        _ensure_candidature_columns()
    except Exception as exc:
        raise RuntimeError("Echec de la mise a jour du schema candidature.") from exc
    # Creation des tables au demarrage si activee (dev). En production, preferer les migrations Alembic.
    try:
        if settings.CREATE_TABLES_ON_STARTUP:
            Base.metadata.create_all(bind=engine)
        if inspect(engine).has_table("users"):
            columns = {column["name"] for column in inspect(engine).get_columns("users")}
            if "email_verified" not in columns:
                # Existing accounts predate verification and remain usable; new public signups opt out.
                with engine.begin() as connection:
                    connection.execute(
                        text("ALTER TABLE users ADD COLUMN email_verified BOOLEAN NOT NULL DEFAULT TRUE")
                    )
    except Exception as exc:
        raise RuntimeError(
            "Echec de l'initialisation du schema au demarrage. "
            "Verifiez les droits/schema (sans exposer d'identifiants)."
        ) from exc
    yield
    engine.dispose()


app = FastAPI(
    title=settings.APP_NAME,
    version="0.1.0",
    description="Plateforme intelligente d'orientation universitaire (IIT / ISB).",
    lifespan=lifespan,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(auth.router, prefix=settings.API_PREFIX)
app.include_router(oauth.router, prefix=settings.API_PREFIX)
app.include_router(users.router, prefix=settings.API_PREFIX)
app.include_router(parcours.router, prefix=settings.API_PREFIX)
app.include_router(equivalences.router, prefix=settings.API_PREFIX)
app.include_router(conversations.router, prefix=settings.API_PREFIX)
app.include_router(agent.router, prefix=settings.API_PREFIX)
app.include_router(candidatures.router, prefix=settings.API_PREFIX)
app.include_router(entretiens.router, prefix=settings.API_PREFIX)
app.include_router(entretien_intelligent.router, prefix=settings.API_PREFIX)
app.include_router(documents.router, prefix=settings.API_PREFIX)
app.include_router(dashboard.router, prefix=settings.API_PREFIX)
app.include_router(admin.router, prefix=settings.API_PREFIX)


@app.exception_handler(APIError)
async def api_error_handler(request, exc: APIError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, "error": {"code": exc.error_code}})


@app.get("/api/health", summary="Salud de l'application")
def health() -> dict:
    return {"status": "ok"}


def _ensure_user_auth_columns(database_engine: Engine = engine) -> None:
    if not inspect(database_engine).has_table("users"):
        return
    columns = {column["name"] for column in inspect(database_engine).get_columns("users")}
    with database_engine.begin() as connection:
        if "password_set" not in columns:
            connection.execute(
                text("ALTER TABLE users ADD COLUMN password_set BOOLEAN NOT NULL DEFAULT TRUE")
            )
        if "email_verified" not in columns:
            connection.execute(
                text("ALTER TABLE users ADD COLUMN email_verified BOOLEAN NOT NULL DEFAULT TRUE")
            )
        if "google_sub" not in columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN google_sub VARCHAR(255)"))
        connection.execute(
            text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_google_sub ON users (google_sub)")
        )


def _ensure_candidature_columns(database_engine: Engine = engine) -> None:
    if not inspect(database_engine).has_table("candidatures"):
        return
    columns = {column["name"] for column in inspect(database_engine).get_columns("candidatures")}
    statements = []
    if "responsable_academique_id" not in columns:
        statements.append("ALTER TABLE candidatures ADD COLUMN responsable_academique_id UUID REFERENCES users(id)")
    if "telephone" not in columns:
        statements.append("ALTER TABLE candidatures ADD COLUMN telephone VARCHAR(40)")
    if "serie_bac" not in columns:
        statements.append("ALTER TABLE candidatures ADD COLUMN serie_bac VARCHAR(120)")
    if "moyenne_generale" not in columns:
        statements.append("ALTER TABLE candidatures ADD COLUMN moyenne_generale VARCHAR(20)")
    if "consentement_donnees" not in columns:
        statements.append("ALTER TABLE candidatures ADD COLUMN consentement_donnees BOOLEAN NOT NULL DEFAULT FALSE")
    if "consentement_contact" not in columns:
        statements.append("ALTER TABLE candidatures ADD COLUMN consentement_contact BOOLEAN NOT NULL DEFAULT FALSE")
    if statements:
        with database_engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))


