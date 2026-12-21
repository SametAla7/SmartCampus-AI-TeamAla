"""Tests - Administration RAG (non operationnelle tant que non configuree)."""

from fastapi.testclient import TestClient

from app.core.config import settings
from app.models.user import UserRole
from app.services.rag_service import is_rag_configured
from tests.conftest import create_user, login_payload


def test_admin_rag_reindex_returns_explicitly_unavailable(client: TestClient, db_session, monkeypatch) -> None:
    # Force the configured-RAG branch so the result does not depend on local .env.
    monkeypatch.setattr(settings, "RAG_CORPUS_DIR", None)
    monkeypatch.setattr(settings, "RAG_VECTOR_STORE", None)
    monkeypatch.setattr(settings, "RAG_EMBEDDING_PROVIDER", None)
    monkeypatch.setattr(settings, "CHATBOT_ENABLED", True)
    monkeypatch.setattr(settings, "RAG_EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2")
    assert is_rag_configured()

    admin = create_user(db_session, "Admin RAG", "admin-rag@test.com", password="password123", role=UserRole.ADMINISTRATEUR)
    token_response = login_payload(client, admin.email)
    response = client.post("/api/admin/rag/reindex", headers={"Authorization": f"Bearer {token_response['access_token']}"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "RAG_REINDEX_NOT_IMPLEMENTED"


def test_candidate_cannot_access_admin_rag(client: TestClient, db_session) -> None:
    candidate = create_user(db_session, "Candidat RAG", "cand-rag@test.com", role=UserRole.CANDIDAT)
    token_response = login_payload(client, candidate.email)
    response = client.get("/api/admin/rag/status", headers={"Authorization": f"Bearer {token_response['access_token']}"})
    assert response.status_code == 403
