from datetime import datetime, timedelta, timezone
from io import BytesIO

from docx import Document as WordDocument
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from app.core.config import settings
from app.models.conversation import Conversation, Message
from app.models.user import UserRole
from app.services.conversation_service import expire_old_conversations
from app.services.document_chunking import chunk_sections
from app.services.document_extraction import ExtractedSection, extract_document
from tests.conftest import auth_headers, create_user, login_payload


def _pdf(path):
    pdf = canvas.Canvas(str(path))
    pdf.drawString(72, 720, "Conditions d'admission IIT")
    pdf.drawString(72, 690, "Les candidats suivent une formation scientifique.")
    pdf.save()


def test_extract_pdf_and_docx_preserving_sections(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    _pdf(pdf_path)
    pdf_result = extract_document(pdf_path, "application/pdf", "guide.pdf")
    assert "admission IIT" in pdf_result.sections[0].texte

    docx_path = tmp_path / "guide.docx"
    word = WordDocument()
    word.add_heading("Admission", level=1)
    word.add_paragraph("Les conditions sont publiées dans ce guide.")
    word.save(docx_path)
    docx_result = extract_document(
        docx_path,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "guide.docx",
    )
    assert docx_result.sections[0].titre == "Admission"
    assert "conditions" in docx_result.sections[0].texte


def test_chunking_keeps_section_and_overlap(monkeypatch):
    monkeypatch.setattr(settings, "RAG_CHUNK_SIZE", 350)
    monkeypatch.setattr(settings, "RAG_CHUNK_OVERLAP", 50)
    content = "Phrase de contexte. " + ("Informations institutionnelles utiles. " * 30)
    chunks = chunk_sections([ExtractedSection("Admissions", content)])
    assert len(chunks) > 1
    assert all(chunk.content.startswith("Section: Admissions") for chunk in chunks)
    first_end = chunks[0].content.split("\n", 1)[1][-30:]
    assert first_end.strip() in chunks[1].content


def test_expire_old_conversation_and_messages(db_session):
    candidate = create_user(db_session, "Expire", "expire@test.com")
    old = Conversation(candidat_id=candidate.id, updated_at=datetime.now(timezone.utc) - timedelta(hours=30))
    recent = Conversation(candidat_id=candidate.id, updated_at=datetime.now(timezone.utc))
    db_session.add_all([old, recent])
    db_session.flush()
    db_session.add_all([
        Message(conversation_id=old.id, contenu="old", sender_id=candidate.id),
        Message(conversation_id=recent.id, contenu="recent", sender_id=candidate.id),
    ])
    db_session.commit()
    assert expire_old_conversations(db_session) == 1
    assert db_session.query(Conversation).filter_by(id=old.id).first() is None
    assert db_session.query(Message).filter_by(conversation_id=old.id).count() == 0
    assert db_session.query(Message).filter_by(conversation_id=recent.id).count() == 1


def test_knowledge_document_routes_are_role_restricted_and_audited(client: TestClient, db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_STORAGE_PATH", str(tmp_path))
    candidate = create_user(db_session, "Candidate", "knowledge-candidate@test.com", role=UserRole.CANDIDAT)
    manager = create_user(db_session, "Manager", "knowledge-manager@test.com", role=UserRole.RESPONSABLE)
    candidate_token = login_payload(client, candidate.email)["access_token"]
    manager_token = login_payload(client, manager.email)["access_token"]
    forbidden = client.get("/api/documents/knowledge", headers=auth_headers(candidate_token))
    assert forbidden.status_code == 403

    buf = BytesIO()
    pdf = canvas.Canvas(buf)
    pdf.drawString(72, 720, "Informations officielles de test")
    pdf.save()
    created = client.post(
        "/api/documents/knowledge",
        data={"titre": "Guide IIT", "categorie": "Admission", "institution": "IIT"},
        files={"file": ("guide.pdf", buf.getvalue(), "application/pdf")},
        headers=auth_headers(manager_token),
    )
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]

    details = client.get(f"/api/documents/knowledge/{document_id}", headers=auth_headers(manager_token))
    assert details.status_code == 200
    assert details.json()["statut_publication"] == "BROUILLON"
    version_list = client.get(f"/api/documents/knowledge/{document_id}/versions", headers=auth_headers(manager_token))
    assert version_list.status_code == 200 and len(version_list.json()) == 1

    updated = client.patch(
        f"/api/documents/knowledge/{document_id}",
        json={"titre": "Guide IIT mis a jour"},
        headers=auth_headers(manager_token),
    )
    assert updated.status_code == 200, updated.text
    audit = client.get(f"/api/documents/knowledge/{document_id}/audit", headers=auth_headers(manager_token))
    assert audit.status_code == 200
    assert [item["action"] for item in audit.json()] == ["METADATA_UPDATED", "CREATED"]


def test_candidate_document_api_remains_separate(client: TestClient):
    # Inspect the public API schema, not FastAPI's internal route implementation.
    paths = client.app.openapi()["paths"]
    assert "/api/candidatures/{candidature_id}/documents" in paths
    assert "/api/documents/knowledge" in paths
