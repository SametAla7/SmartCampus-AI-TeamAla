"""Tests - Gestion academique (formations, specialites, programmes, matieres, conditions)."""

import uuid

from fastapi.testclient import TestClient

from app.models.candidature import Candidature
from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.user import UserRole
from tests.conftest import auth_headers, create_user, login_payload


def _responsable_headers(client: TestClient, db_session) -> dict:
    create_user(db_session, "Responsable", "responsable@test.com", "password123", UserRole.RESPONSABLE)
    token = login_payload(client, "responsable@test.com")["access_token"]
    return auth_headers(token)


def _candidat_headers(client: TestClient, db_session) -> dict:
    create_user(db_session, "Candidat", "candidat@test.com", "password123", UserRole.CANDIDAT)
    token = login_payload(client, "candidat@test.com")["access_token"]
    return auth_headers(token)


def _create_formation(client: TestClient, headers: dict, nom="Informatique", etablissement="IIT") -> dict:
    res = client.post(
        "/api/formations",
        json={"nom": nom, "description": "Desc", "etablissement": etablissement},
        headers=headers,
    )
    assert res.status_code == 201, res.text
    return res.json()


# ---------- Formations ----------

def test_formation_crud(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    created = _create_formation(client, headers)

    got = client.get(f"/api/formations/{created['id']}")
    assert got.status_code == 200
    assert got.json()["nom"] == "Informatique"

    upd = client.put(f"/api/formations/{created['id']}", json={"nom": "Info"}, headers=headers)
    assert upd.status_code == 200
    assert upd.json()["nom"] == "Info"

    listing = client.get("/api/formations", params={"q": "Inf"})
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    delete = client.delete(f"/api/formations/{created['id']}", headers=headers)
    assert delete.status_code == 204

    missing = client.get(f"/api/formations/{created['id']}")
    assert missing.status_code == 404


def test_formation_filters_and_pagination(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    _create_formation(client, headers, nom="Informatique", etablissement="IIT")
    _create_formation(client, headers, nom="Business", etablissement="ISB")

    res = client.get("/api/formations", params={"etablissement": "ISB", "page": 1, "limit": 1})
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 1
    assert body["items"][0]["nom"] == "Business"


def test_formation_unauthorized_and_invalid(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    cand_headers = _candidat_headers(client, db_session)
    created = _create_formation(client, headers)

    forbidden = client.post("/api/formations", json={"nom": "X", "etablissement": "IIT"}, headers=cand_headers)
    assert forbidden.status_code in (403, 422)  # 422 for min_length, 403 for role

    forbidden2 = client.delete(f"/api/formations/{created['id']}", headers=cand_headers)
    assert forbidden2.status_code == 403

    invalid = client.post("/api/formations", json={"nom": "A", "etablissement": "IIT"}, headers=headers)
    assert invalid.status_code == 422

    missing = client.put(f"/api/formations/{uuid.uuid4()}", json={"nom": "Test"}, headers=headers)
    assert missing.status_code == 404


def test_formation_delete_conflict_when_candidature_exists(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    created = _create_formation(client, headers)
    # create candidature linked to parcours/formation
    candidat = create_user(db_session, "Cand2", "cand2@test.com", "password123", UserRole.CANDIDAT)
    parcours = db_session.query(Parcours).filter(Parcours.id == uuid.UUID(created["id"])).first()
    db_session.add(Candidature(candidat_id=candidat.id, parcours_id=parcours.id))
    db_session.commit()

    res = client.delete(f"/api/formations/{created['id']}", headers=headers)
    assert res.status_code == 409


# ---------- Specialites ----------

def test_specialite_crud_and_filter(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    formation = _create_formation(client, headers)
    payload = {"nom": "Genie Logiciel", "code": "GL", "description": "Spec", "formation_id": formation["id"]}
    res = client.post("/api/specialites", json=payload, headers=headers)
    assert res.status_code == 201
    spec = res.json()

    got = client.get(f"/api/specialites/{spec['id']}")
    assert got.status_code == 200

    listing = client.get("/api/specialites", params={"formation_id": formation["id"], "q": "Genie"})
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    upd = client.put(f"/api/specialites/{spec['id']}", json={"nom": "GL2"}, headers=headers)
    assert upd.status_code == 200
    assert upd.json()["nom"] == "GL2"

    delete = client.delete(f"/api/specialites/{spec['id']}", headers=headers)
    assert delete.status_code == 204


def test_specialite_invalid_formation_and_unauthorized(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    cand_headers = _candidat_headers(client, db_session)
    bad = client.post(
        "/api/specialites",
        json={"nom": "Spec", "formation_id": str(uuid.uuid4())},
        headers=headers,
    )
    assert bad.status_code == 404

    formation = _create_formation(client, headers)
    forbidden = client.post(
        "/api/specialites",
        json={"nom": "Spec", "formation_id": formation["id"]},
        headers=cand_headers,
    )
    assert forbidden.status_code == 403


# ---------- Programmes pedagogiques ----------

def test_programme_crud_filters_and_relation(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    formation = _create_formation(client, headers)
    spec = client.post(
        "/api/specialites",
        json={"nom": "Data", "formation_id": formation["id"]},
        headers=headers,
    ).json()

    payload = {
        "titre": "Licence Data",
        "description": "Programme",
        "niveau": "Licence",
        "formation_id": formation["id"],
        "specialite_id": spec["id"],
    }
    res = client.post("/api/programmes-pedagogiques", json=payload, headers=headers)
    assert res.status_code == 201
    prog = res.json()

    listing = client.get("/api/programmes-pedagogiques", params={"formation_id": formation["id"], "niveau": "Lic"})
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    upd = client.put(f"/api/programmes-pedagogiques/{prog['id']}", json={"titre": "Licence Data 2"}, headers=headers)
    assert upd.status_code == 200
    assert upd.json()["titre"] == "Licence Data 2"

    delete = client.delete(f"/api/programmes-pedagogiques/{prog['id']}", headers=headers)
    assert delete.status_code == 204


def test_programme_specialite_mismatch(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    f1 = _create_formation(client, headers, nom="F1")
    f2 = _create_formation(client, headers, nom="F2")
    spec = client.post("/api/specialites", json={"nom": "SpecF1", "formation_id": f1["id"]}, headers=headers).json()

    bad = client.post(
        "/api/programmes-pedagogiques",
        json={"titre": "Prog", "formation_id": f2["id"], "specialite_id": spec["id"]},
        headers=headers,
    )
    assert bad.status_code == 400


# ---------- Matieres ----------

def test_matiere_crud_filter_and_relation(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    formation = _create_formation(client, headers)
    prog = client.post(
        "/api/programmes-pedagogiques",
        json={"titre": "Prog", "formation_id": formation["id"]},
        headers=headers,
    ).json()

    res = client.post(
        "/api/matieres",
        json={"nom": "Algorithmique", "code": "ALG1", "credits": 3.0, "semestre": 1, "programme_id": prog["id"]},
        headers=headers,
    )
    assert res.status_code == 201
    mat = res.json()

    listing = client.get("/api/matieres", params={"programme_id": prog["id"], "semestre": 1, "q": "Algo"})
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    upd = client.put(f"/api/matieres/{mat['id']}", json={"nom": "Algo Avancee", "credits": 4.0}, headers=headers)
    assert upd.status_code == 200
    assert upd.json()["credits"] == 4.0

    bad = client.post(
        "/api/matieres",
        json={"nom": "Matiere inconnue", "programme_id": str(uuid.uuid4())},
        headers=headers,
    )
    assert bad.status_code == 404

    delete = client.delete(f"/api/matieres/{mat['id']}", headers=headers)
    assert delete.status_code == 204


# ---------- Conditions d'admission ----------

def test_condition_admission_crud_filter_and_unauthorized(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    cand_headers = _candidat_headers(client, db_session)
    formation = _create_formation(client, headers)

    res = client.post(
        "/api/conditions-admission",
        json={"titre": "Bac", "description": "Avoir le bac", "type_condition": "diplome", "formation_id": formation["id"]},
        headers=headers,
    )
    assert res.status_code == 201
    cond = res.json()
    assert cond["statut"] == "DRAFT"

    # brouillon non visible publiquement
    public_listing = client.get("/api/conditions-admission", params={"formation_id": formation["id"], "type_condition": "dip", "q": "Bac"})
    assert public_listing.status_code == 200
    assert public_listing.json()["total"] == 0

    # visible pour responsable en mode gestion
    responsable_listing = client.get(
        "/api/conditions-admission",
        params={"formation_id": formation["id"], "type_condition": "dip", "q": "Bac", "officiel_uniquement": False},
        headers=headers,
    )
    assert responsable_listing.status_code == 200
    assert responsable_listing.json()["total"] == 1

    # publication puis visibilite publique
    pub = client.post(f"/api/conditions-admission/{cond['id']}/publier", headers=headers)
    assert pub.status_code == 200
    assert pub.json()["statut"] == "PUBLISHED"

    listing = client.get("/api/conditions-admission", params={"formation_id": formation["id"], "type_condition": "dip", "q": "Bac"})
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    upd = client.put(f"/api/conditions-admission/{cond['id']}", json={"titre": "Baccalaureat"}, headers=headers)
    assert upd.status_code == 200
    assert upd.json()["titre"] == "Baccalaureat"

    forbidden = client.delete(f"/api/conditions-admission/{cond['id']}", headers=cand_headers)
    assert forbidden.status_code == 403

    delete = client.delete(f"/api/conditions-admission/{cond['id']}", headers=headers)
    assert delete.status_code == 204

    missing = client.get(f"/api/conditions-admission/{cond['id']}")
    assert missing.status_code == 404
