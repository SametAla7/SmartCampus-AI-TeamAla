"""Point d'entree de l'application SmartCampus AI."""

import logging
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, inspect, text

from app.api import (
    admin,
    auth,
    candidatures,
    conditions_admission,
    conversations,
    dashboard,
    documents,
    entretiens,
    formations,
    frais_scolarite,
    matieres,
    modalites_paiement,
    oauth,
    parcours,
    programmes_pedagogiques,
    specialites,
    users,
)
from app.core.config import settings
from app.core.errors import APIError
from app.db.base import Base
from app.db.migrations import ensure_document_catalog_schema
from app.db.session import db_diagnostics, engine
from app.services.document_worker import run_background_maintenance
import app.models  # register all ORM models before schema creation

logger = logging.getLogger("smartcampus")


@asynccontextmanager
async def lifespan(app: FastAPI):
    worker_task = None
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
    # Initialisation du schema au demarrage : developpement uniquement.
    # En production, CREATE_TABLES_ON_STARTUP=false : aucun DDL automatique.
    # La gestion du schema est alors exclusivement assuree par les migrations SQL.
    try:
        if settings.CREATE_TABLES_ON_STARTUP:
            _ensure_user_auth_columns()
            Base.metadata.create_all(bind=engine)
            # Les comptes existants avant la verification restent utilisables ;
            # `_ensure_user_auth_columns` applique deja ce schema (houssem + master).
        # Migrations idempotentes du catalogue (master) : aucune creation de table
        # implicite, y compris quand CREATE_TABLES_ON_STARTUP=false.
        ensure_document_catalog_schema(engine)
    except Exception as exc:
        raise RuntimeError(
            "Echec de l'initialisation du schema au demarrage. "
            "Verifiez les droits/schema (sans exposer d'identifiants)."
        ) from exc
    if settings.DOCUMENT_SYNC_WORKER_ENABLED:
        worker_task = asyncio.create_task(run_background_maintenance(), name="smartcampus-document-worker")
    try:
        yield
    finally:
        if worker_task is not None:
            worker_task.cancel()
            try:
                await worker_task
            except asyncio.CancelledError:
                pass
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
app.include_router(formations.router, prefix=settings.API_PREFIX)
app.include_router(specialites.router, prefix=settings.API_PREFIX)
app.include_router(programmes_pedagogiques.router, prefix=settings.API_PREFIX)
app.include_router(matieres.router, prefix=settings.API_PREFIX)
app.include_router(conditions_admission.router, prefix=settings.API_PREFIX)
app.include_router(frais_scolarite.router, prefix=settings.API_PREFIX)
app.include_router(modalites_paiement.router, prefix=settings.API_PREFIX)
app.include_router(conversations.router, prefix=settings.API_PREFIX)
app.include_router(candidatures.router, prefix=settings.API_PREFIX)
app.include_router(entretiens.router, prefix=settings.API_PREFIX)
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
