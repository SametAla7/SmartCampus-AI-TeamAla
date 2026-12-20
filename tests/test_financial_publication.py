"""Tests - Frais de scolarite, modalites de paiement, publication/validite."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.models.modalite_paiement import ModalitePaiementEcheance
from app.models.user import UserRole
from app.services.publication_service import (
    ensure_utc_datetime,
    ensure_valid_period,
    is_currently_valid,
    normalize_publication_fields,
)
from tests.conftest import auth_headers, create_user, login_payload


def _responsable_headers(client: TestClient, db_session) -> dict:
    create_user(db_session, "Responsable", "responsable-fin@test.com", "password123", UserRole.RESPONSABLE)
    token = login_payload(client, "responsable-fin@test.com")["access_token"]
    return auth_headers(token)


def _candidat_headers(client: TestClient, db_session) -> dict:
    create_user(db_session, "Candidat", "candidat-fin@test.com", "password123", UserRole.CANDIDAT)
    token = login_payload(client, "candidat-fin@test.com")["access_token"]
    return auth_headers(token)


def _create_formation(client: TestClient, headers: dict, nom="Informatique") -> dict:
    res = client.post("/api/formations", json={"nom": nom, "description": "Desc", "etablissement": "IIT"}, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()


# ---------- Frais de scolarite ----------

def test_frais_scolarite_crud_filters_and_permissions(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    cand = _candidat_headers(client, db_session)
    formation = _create_formation(client, headers)

    payload = {
        "formation_id": formation["id"],
        "montant": 4500.0,
        "devise": "TND",
        "annee_universitaire": "2026-2027",
        "description": "Frais annuels",
        "statut": "DRAFT",
    }
    res = client.post("/api/frais-scolarite", json=payload, headers=headers)
    assert res.status_code == 201
    frais = res.json()
    assert frais["statut"] == "DRAFT"

    # candidat ne peut pas creer
    forbidden = client.post("/api/frais-scolarite", json=payload, headers=cand)
    assert forbidden.status_code == 403

    # brouillon invisible publiquement
    public_list = client.get("/api/frais-scolarite", params={"formation_id": formation["id"]})
    assert public_list.status_code == 200
    assert public_list.json()["total"] == 0

    # responsable voit en mode gestion
    manager_list = client.get("/api/frais-scolarite", params={"formation_id": formation["id"], "officiel_uniquement": False}, headers=headers)
    assert manager_list.status_code == 200
    assert manager_list.json()["total"] == 1

    # publish
    pub = client.post(f"/api/frais-scolarite/{frais['id']}/publier", headers=headers)
    assert pub.status_code == 200
    assert pub.json()["statut"] == "PUBLISHED"
    assert pub.json()["published_at"] is not None

    # visible publiquement
    public_list2 = client.get("/api/frais-scolarite", params={"formation_id": formation["id"], "annee_universitaire": "2026"})
    assert public_list2.status_code == 200
    assert public_list2.json()["total"] == 1

    # update
    upd = client.put(f"/api/frais-scolarite/{frais['id']}", json={"montant": 5000.0, "description": "Maj"}, headers=headers)
    assert upd.status_code == 200
    assert upd.json()["montant"] == 5000.0

    # get detail public
    detail = client.get(f"/api/frais-scolarite/{frais['id']}")
    assert detail.status_code == 200

    # delete forbidden for candidate
    del_forbidden = client.delete(f"/api/frais-scolarite/{frais['id']}", headers=cand)
    assert del_forbidden.status_code == 403

    # delete ok
    deleted = client.delete(f"/api/frais-scolarite/{frais['id']}", headers=headers)
    assert deleted.status_code == 204
    assert client.get(f"/api/frais-scolarite/{frais['id']}").status_code == 404


def test_frais_scolarite_validity_and_visibility_rules(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    formation = _create_formation(client, headers)
    now = datetime.now(timezone.utc)

    # published but future validity -> not visible
    future = client.post("/api/frais-scolarite", json={
        "formation_id": formation["id"], "montant": 1000, "annee_universitaire": "2027-2028",
        "statut": "PUBLISHED", "valid_from": (now + timedelta(days=10)).isoformat(),
    }, headers=headers)
    assert future.status_code == 201
    future_id = future.json()["id"]

    # expired -> not visible
    expired = client.post("/api/frais-scolarite", json={
        "formation_id": formation["id"], "montant": 2000, "annee_universitaire": "2024-2025",
        "statut": "PUBLISHED", "valid_from": (now - timedelta(days=365)).isoformat(),
        "valid_until": (now - timedelta(days=10)).isoformat(),
    }, headers=headers)
    assert expired.status_code == 201
    expired_id = expired.json()["id"]

    # currently valid
    valid = client.post("/api/frais-scolarite", json={
        "formation_id": formation["id"], "montant": 3000, "annee_universitaire": "2026-2027",
        "statut": "PUBLISHED", "valid_from": (now - timedelta(days=1)).isoformat(),
        "valid_until": (now + timedelta(days=30)).isoformat(),
    }, headers=headers)
    assert valid.status_code == 201
    valid_id = valid.json()["id"]

    public_list = client.get("/api/frais-scolarite", params={"formation_id": formation["id"]})
    assert public_list.status_code == 200
    ids = [i["id"] for i in public_list.json()["items"]]
    assert valid_id in ids
    assert future_id not in ids
    assert expired_id not in ids

    # direct detail should hide future/expired
    assert client.get(f"/api/frais-scolarite/{future_id}").status_code == 404
    assert client.get(f"/api/frais-scolarite/{expired_id}").status_code == 404
    assert client.get(f"/api/frais-scolarite/{valid_id}").status_code == 200

    # responsable can see all in management mode
    manager = client.get("/api/frais-scolarite", params={"formation_id": formation["id"], "officiel_uniquement": False}, headers=headers)
    assert manager.json()["total"] == 3


def test_frais_scolarite_invalid_period_and_filters(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    formation = _create_formation(client, headers)
    now = datetime.now(timezone.utc)

    bad = client.post("/api/frais-scolarite", json={
        "formation_id": formation["id"], "montant": 1000, "annee_universitaire": "2026-2027",
        "valid_from": (now + timedelta(days=10)).isoformat(),
        "valid_until": (now + timedelta(days=1)).isoformat(),
    }, headers=headers)
    assert bad.status_code == 400

    # create two valid published for filters
    for montant, annee in [(1000, "2025-2026"), (2000, "2026-2027")]:
        r = client.post("/api/frais-scolarite", json={
            "formation_id": formation["id"], "montant": montant, "annee_universitaire": annee,
            "statut": "PUBLISHED",
        }, headers=headers)
        assert r.status_code == 201

    filtered = client.get("/api/frais-scolarite", params={"annee_universitaire": "2026-2027", "montant_min": 1500})
    assert filtered.status_code == 200
    body = filtered.json()
    assert body["total"] == 1
    assert body["items"][0]["montant"] == 2000


# ---------- Modalites de paiement ----------

def test_modalite_paiement_crud_and_public_visibility(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    cand = _candidat_headers(client, db_session)
    formation = _create_formation(client, headers)

    frais = client.post("/api/frais-scolarite", json={
        "formation_id": formation["id"], "montant": 3000, "annee_universitaire": "2026-2027", "statut": "PUBLISHED"
    }, headers=headers).json()

    payload = {
        "formation_id": formation["id"],
        "frais_scolarite_id": frais["id"],
        "type_paiement": "Trimestriel",
        "nombre_tranches": 3,
        "description": "Paiement en 3 fois",
        "echeances": [
            {"numero": 1, "montant": 1000},
            {"numero": 2, "montant": 1000},
            {"numero": 3, "montant": 1000},
        ],
    }
    res = client.post("/api/modalites-paiement", json=payload, headers=headers)
    assert res.status_code == 201, res.text
    mod = res.json()
    assert mod["statut"] == "DRAFT"
    assert len(mod["echeances"]) == 3

    # candidate cannot create
    assert client.post("/api/modalites-paiement", json=payload, headers=cand).status_code == 403

    # draft hidden
    assert client.get("/api/modalites-paiement", params={"formation_id": formation["id"]}).json()["total"] == 0

    # publish
    pub = client.post(f"/api/modalites-paiement/{mod['id']}/publier", headers=headers)
    assert pub.status_code == 200
    assert pub.json()["statut"] == "PUBLISHED"

    # visible + filter
    listing = client.get("/api/modalites-paiement", params={"formation_id": formation["id"], "type_paiement": "Trim"})
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    # update
    upd = client.put(f"/api/modalites-paiement/{mod['id']}", json={"description": "Maj"}, headers=headers)
    assert upd.status_code == 200
    assert upd.json()["description"] == "Maj"

    # delete
    assert client.delete(f"/api/modalites-paiement/{mod['id']}", headers=cand).status_code == 403
    assert client.delete(f"/api/modalites-paiement/{mod['id']}", headers=headers).status_code == 204


def test_modalite_paiement_validation_coherence(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    formation = _create_formation(client, headers)
    other = _create_formation(client, headers, nom="Business")
    frais = client.post("/api/frais-scolarite", json={
        "formation_id": formation["id"], "montant": 3000, "annee_universitaire": "2026-2027", "statut": "PUBLISHED"
    }, headers=headers).json()

    # bad percentage sum
    bad_pct = client.post("/api/modalites-paiement", json={
        "formation_id": formation["id"], "frais_scolarite_id": frais["id"], "type_paiement": "Semestriel",
        "nombre_tranches": 2,
        "echeances": [
            {"numero": 1, "pourcentage": 40},
            {"numero": 2, "pourcentage": 40},
        ],
    }, headers=headers)
    assert bad_pct.status_code == 400

    # bad amount sum vs frais
    bad_amount = client.post("/api/modalites-paiement", json={
        "formation_id": formation["id"], "frais_scolarite_id": frais["id"], "type_paiement": "Semestriel",
        "nombre_tranches": 2,
        "echeances": [
            {"numero": 1, "montant": 1000},
            {"numero": 2, "montant": 1000},
        ],
    }, headers=headers)
    assert bad_amount.status_code == 400

    # mismatched frais formation
    bad_form = client.post("/api/modalites-paiement", json={
        "formation_id": other["id"], "frais_scolarite_id": frais["id"], "type_paiement": "Annuel",
        "nombre_tranches": 1, "echeances": [{"numero": 1, "montant": 3000, "pourcentage": 100}],
    }, headers=headers)
    assert bad_form.status_code == 400

    # invalid period
    now = datetime.now(timezone.utc)
    bad_period = client.post("/api/modalites-paiement", json={
        "formation_id": formation["id"], "type_paiement": "Annuel", "nombre_tranches": 1,
        "valid_from": (now + timedelta(days=2)).isoformat(),
        "valid_until": (now + timedelta(days=1)).isoformat(),
    }, headers=headers)
    assert bad_period.status_code == 400

    # duplicate echeance numbers
    bad_nums = client.post("/api/modalites-paiement", json={
        "formation_id": formation["id"], "type_paiement": "Test", "nombre_tranches": 2,
        "echeances": [{"numero": 1, "pourcentage": 50}, {"numero": 1, "pourcentage": 50}],
    }, headers=headers)
    assert bad_nums.status_code == 400


def test_modalite_paiement_future_and_expired_visibility(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    formation = _create_formation(client, headers)
    now = datetime.now(timezone.utc)

    future = client.post("/api/modalites-paiement", json={
        "formation_id": formation["id"], "type_paiement": "Future", "nombre_tranches": 1,
        "statut": "PUBLISHED", "valid_from": (now + timedelta(days=5)).isoformat(),
    }, headers=headers).json()
    expired = client.post("/api/modalites-paiement", json={
        "formation_id": formation["id"], "type_paiement": "Expired", "nombre_tranches": 1,
        "statut": "PUBLISHED", "valid_from": (now - timedelta(days=10)).isoformat(),
        "valid_until": (now - timedelta(days=1)).isoformat(),
    }, headers=headers).json()
    valid = client.post("/api/modalites-paiement", json={
        "formation_id": formation["id"], "type_paiement": "Valid", "nombre_tranches": 1,
        "statut": "PUBLISHED", "valid_from": (now - timedelta(days=1)).isoformat(),
        "valid_until": (now + timedelta(days=10)).isoformat(),
    }, headers=headers).json()

    ids = [i["id"] for i in client.get("/api/modalites-paiement", params={"formation_id": formation["id"]}).json()["items"]]
    assert valid["id"] in ids
    assert future["id"] not in ids
    assert expired["id"] not in ids


# ---------- Conditions d'admission publication/validite ----------

def test_condition_admission_publication_validity_rules(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    formation = _create_formation(client, headers)
    now = datetime.now(timezone.utc)

    draft = client.post("/api/conditions-admission", json={
        "formation_id": formation["id"], "titre": "Draft", "statut": "DRAFT"
    }, headers=headers).json()
    future = client.post("/api/conditions-admission", json={
        "formation_id": formation["id"], "titre": "Future", "statut": "PUBLISHED",
        "valid_from": (now + timedelta(days=3)).isoformat(),
    }, headers=headers).json()
    expired = client.post("/api/conditions-admission", json={
        "formation_id": formation["id"], "titre": "Expired", "statut": "PUBLISHED",
        "valid_from": (now - timedelta(days=10)).isoformat(), "valid_until": (now - timedelta(days=1)).isoformat(),
    }, headers=headers).json()
    valid = client.post("/api/conditions-admission", json={
        "formation_id": formation["id"], "titre": "Valid", "statut": "PUBLISHED",
        "valid_from": (now - timedelta(days=1)).isoformat(), "valid_until": (now + timedelta(days=10)).isoformat(),
    }, headers=headers).json()

    public = client.get("/api/conditions-admission", params={"formation_id": formation["id"]}).json()
    ids = [i["id"] for i in public["items"]]
    assert valid["id"] in ids
    assert draft["id"] not in ids
    assert future["id"] not in ids
    assert expired["id"] not in ids

    assert client.get(f"/api/conditions-admission/{draft['id']}").status_code == 404
    assert client.get(f"/api/conditions-admission/{future['id']}").status_code == 404
    assert client.get(f"/api/conditions-admission/{expired['id']}").status_code == 404

    # depublier
    dep = client.post(f"/api/conditions-admission/{valid['id']}/depublier", headers=headers)
    assert dep.status_code == 200
    assert dep.json()["statut"] == "DRAFT"
    assert client.get(f"/api/conditions-admission/{valid['id']}").status_code == 404

    # archive
    arc = client.post(f"/api/conditions-admission/{valid['id']}/archiver", headers=headers)
    assert arc.status_code == 200
    assert arc.json()["statut"] == "ARCHIVED"


def test_condition_admission_invalid_period(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    formation = _create_formation(client, headers)
    now = datetime.now(timezone.utc)
    bad = client.post("/api/conditions-admission", json={
        "formation_id": formation["id"], "titre": "Bad",
        "valid_from": (now + timedelta(days=5)).isoformat(),
        "valid_until": (now + timedelta(days=1)).isoformat(),
    }, headers=headers)
    assert bad.status_code == 400


# ---------- Corrections : dates naive/aware ----------

def test_publication_dates_normalize_naive_and_aware_to_utc() -> None:
    naive = datetime(2026, 1, 1)
    aware = datetime(2026, 2, 1, tzinfo=timezone.utc)

    valid_from, valid_until = ensure_valid_period(naive, aware)
    assert valid_from == datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert valid_until == aware

    assert is_currently_valid(
        naive,
        aware,
        now=datetime(2026, 1, 15, tzinfo=timezone.utc),
    ) is True
    assert is_currently_valid(
        datetime(2026, 1, 20),
        aware,
        now=datetime(2026, 1, 15, tzinfo=timezone.utc),
    ) is False

    pub = normalize_publication_fields(
        statut="PUBLISHED",
        valid_from=naive,
        valid_until=aware,
        published_at=datetime(2026, 1, 10),
    )
    assert pub["valid_from"].tzinfo is not None
    assert pub["valid_until"].tzinfo is not None
    assert pub["published_at"].tzinfo is not None


def test_api_accepts_mixed_naive_and_aware_validity_dates(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    formation = _create_formation(client, headers)
    valid_from = "2026-10-01T00:00:00"
    valid_until = "2026-11-01T00:00:00+00:00"

    cases = [
        ("/api/frais-scolarite", {"montant": 1000, "annee_universitaire": "2026-2027"}),
        ("/api/modalites-paiement", {"type_paiement": "Annuel", "nombre_tranches": 1}),
        ("/api/conditions-admission", {"titre": "Dates mixtes"}),
    ]
    for path, extra in cases:
        res = client.post(
            path,
            json={"formation_id": formation["id"], "valid_from": valid_from, "valid_until": valid_until, **extra},
            headers=headers,
        )
        assert res.status_code == 201, res.text
        body = res.json()
        normalized_from = ensure_utc_datetime(datetime.fromisoformat(body["valid_from"]))
        normalized_until = ensure_utc_datetime(datetime.fromisoformat(body["valid_until"]))
        assert normalized_from is not None and normalized_until is not None
        assert normalized_until >= normalized_from

    # Periode invalide avec formats mixtes : 400, jamais 500
    bad = client.post("/api/frais-scolarite", json={
        "formation_id": formation["id"],
        "montant": 1000,
        "annee_universitaire": "2026-2027",
        "valid_from": "2026-10-01T00:00:00",
        "valid_until": "2026-09-01T00:00:00+00:00",
    }, headers=headers)
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "INVALID_VALIDITY_PERIOD"


# ---------- Corrections : coherence formation/frais ----------

def test_changing_frais_formation_with_linked_modalites_is_rejected(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    f1 = _create_formation(client, headers, nom="F1")
    f2 = _create_formation(client, headers, nom="F2")

    frais = client.post("/api/frais-scolarite", json={
        "formation_id": f1["id"], "montant": 1000, "annee_universitaire": "2026-2027"
    }, headers=headers)
    assert frais.status_code == 201
    frais_id = frais.json()["id"]

    modalite = client.post("/api/modalites-paiement", json={
        "formation_id": f1["id"],
        "frais_scolarite_id": frais_id,
        "type_paiement": "Annuel",
        "nombre_tranches": 1,
        "echeances": [{"numero": 1, "montant": 1000}],
    }, headers=headers)
    assert modalite.status_code == 201, modalite.text
    modalite_id = modalite.json()["id"]

    rejected = client.put(
        f"/api/frais-scolarite/{frais_id}",
        json={"formation_id": f2["id"]},
        headers=headers,
    )
    assert rejected.status_code == 400
    assert rejected.json()["error"]["code"] == "FRAIS_SCOLARITE_FORMATION_CHANGE_WITH_MODALITES"

    frais_after = client.get(f"/api/frais-scolarite/{frais_id}", headers=headers).json()
    modalite_after = client.get(f"/api/modalites-paiement/{modalite_id}", headers=headers).json()
    assert frais_after["formation_id"] == f1["id"]
    assert modalite_after["formation_id"] == f1["id"]
    assert modalite_after["frais_scolarite_id"] == frais_id


# ---------- Securite : actions de publication et contournements ----------

@pytest.mark.parametrize("action", ["publier", "depublier", "archiver"])
@pytest.mark.parametrize(
    "path, extra",
    [
        ("/api/frais-scolarite", {"montant": 100, "annee_universitaire": "2026-2027"}),
        ("/api/modalites-paiement", {"type_paiement": "Annuel", "nombre_tranches": 1}),
        ("/api/conditions-admission", {"titre": "Bac"}),
    ],
)
def test_publication_actions_forbidden_for_unauthorized_users(
    client: TestClient, db_session, path: str, extra: dict, action: str
) -> None:
    headers = _responsable_headers(client, db_session)
    cand = _candidat_headers(client, db_session)
    formation = _create_formation(client, headers)

    created = client.post(path, json={"formation_id": formation["id"], **extra}, headers=headers)
    assert created.status_code == 201, created.text
    url = f"{path}/{created.json()['id']}/{action}"

    assert client.post(url, headers=cand).status_code == 403
    assert client.post(url).status_code == 401


def test_invalid_token_cannot_bypass_official_filters(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    formation = _create_formation(client, headers)
    invalid_headers = {"Authorization": "Bearer invalid-token"}
    params = {
        "formation_id": formation["id"],
        "officiel_uniquement": "false",
        "statut": "DRAFT",
    }

    cases = [
        ("/api/frais-scolarite", {"montant": 100, "annee_universitaire": "2026-2027"}),
        ("/api/modalites-paiement", {"type_paiement": "Annuel", "nombre_tranches": 1}),
        ("/api/conditions-admission", {"titre": "Brouillon"}),
    ]
    for path, extra in cases:
        created = client.post(path, json={"formation_id": formation["id"], **extra}, headers=headers)
        assert created.status_code == 201, created.text
        ident = created.json()["id"]

        listing = client.get(path, params=params, headers=invalid_headers)
        assert listing.status_code == 200
        assert listing.json()["total"] == 0

        detail = client.get(f"{path}/{ident}", headers=invalid_headers)
        assert detail.status_code == 404


# ---------- Contrainte base : unicite des numeros d'echeances ----------

def test_echeance_numero_unique_constraint_in_database(client: TestClient, db_session) -> None:
    headers = _responsable_headers(client, db_session)
    formation = _create_formation(client, headers)
    modalite = client.post("/api/modalites-paiement", json={
        "formation_id": formation["id"],
        "type_paiement": "Annuel",
        "nombre_tranches": 1,
    }, headers=headers)
    assert modalite.status_code == 201, modalite.text
    modalite_id = uuid.UUID(modalite.json()["id"])

    db_session.add(ModalitePaiementEcheance(modalite_id=modalite_id, numero=1, montant=50))
    db_session.add(ModalitePaiementEcheance(modalite_id=modalite_id, numero=1, montant=50))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
