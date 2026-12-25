"""Tests - Equivalences academiques (SA-71, SA-72)."""

from fastapi.testclient import TestClient

from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.user import UserRole
from tests.conftest import auth_headers, create_user, login_payload


def test_rapport_matieres_manquantes_et_decision_protegee(client: TestClient, db_session) -> None:
    parcours = Parcours(nom="Informatique", description="Test", etablissement=ParcoursEtablissement.IIT)
    db_session.add(parcours)
    db_session.commit()
    create_user(db_session, "Candidat", "cand-eq@test.com", role=UserRole.CANDIDAT)
    create_user(db_session, "Responsable", "resp-eq@test.com", role=UserRole.RESPONSABLE_ACADEMIQUE)
    h_cand = auth_headers(login_payload(client, "cand-eq@test.com")["access_token"])
    h_resp = auth_headers(login_payload(client, "resp-eq@test.com")["access_token"])

    demande = client.post(
        "/api/equivalences",
        json={"parcours_cible_id": str(parcours.id), "matieres": [{"nom_matiere": "Algorithmique"}]},
        headers=h_cand,
    ).json()
    url = f"/api/equivalences/{demande['id']}"

    # Pas de decision avant l'analyse.
    assert client.post(f"{url}/decision", json={"accepter": True}, headers=h_resp).status_code == 400

    analyse = client.post(f"{url}/analyze", headers=h_cand).json()
    manquantes = analyse["rapport"].split("a verifier: ")[1]
    assert "Programmation" in manquantes
    assert "Algorithmique" not in manquantes

    assert client.post(f"{url}/decision", json={"accepter": True}, headers=h_resp).status_code == 200

    # La decision ne peut pas etre ecrasee.
    assert client.post(f"{url}/analyze", headers=h_cand).status_code == 400
    assert client.get(url, headers=h_cand).json()["statut"] == "ACCEPTEE"
