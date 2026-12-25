"""Tests - Agent guidé (SA-76) et entretien intelligent (SA-78 à SA-80)."""

from fastapi.testclient import TestClient

from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.user import UserRole
from tests.conftest import auth_headers, create_user, login_payload


def _setup(client: TestClient, db):
    parcours = Parcours(
        nom="Informatique",
        description="Parcours test",
        etablissement=ParcoursEtablissement.IIT,
    )
    db.add(parcours)
    db.commit()
    db.refresh(parcours)

    candidat = create_user(db, "Candidat", "cand-ia@test.com", role=UserRole.CANDIDAT)
    responsable = create_user(db, "Responsable", "resp-ia@test.com", role=UserRole.RESPONSABLE_ACADEMIQUE)
    create_user(db, "Intervieweur", "inter-ia@test.com", role=UserRole.RESPONSABLE_ENTRETIEN)
    h_cand = auth_headers(login_payload(client, candidat.email)["access_token"])
    h_resp = auth_headers(login_payload(client, responsable.email)["access_token"])
    return parcours, candidat, h_cand, h_resp


def test_agent_collects_progressively_recaps_and_requires_confirmation(client: TestClient, db_session) -> None:
    parcours, _, headers, _ = _setup(client, db_session)

    start = client.post("/api/agent/sessions", json={}, headers=headers)
    assert start.status_code == 201, start.text
    session = start.json()
    sid = session["id"]
    assert session["statut"] == "EN_COURS"
    assert session["champs_manquants"] == [
        "parcours_id", "telephone", "serie_bac", "moyenne_generale",
        "consentement_donnees", "consentement_contact",
    ]
    assert client.get("/api/candidatures", headers=headers).json()["total"] == 0

    etapes = [
        ("Informatique", "telephone"),
        ("+216 20 000 000", "serie_bac"),
        ("Mathématiques", "moyenne_generale"),
        ("15,5", "consentement_donnees"),
        ("oui", "consentement_contact"),
        ("oui", "date_entretien"),
    ]
    for message, champ_suivant in etapes:
        reponse = client.post(f"/api/agent/sessions/{sid}/messages", json={"contenu": message}, headers=headers)
        assert reponse.status_code == 200, reponse.text
        etat_intermediaire = reponse.json()["session"]
        if champ_suivant == "date_entretien":
            assert "rendez-vous" in etat_intermediaire["question_courante"]
        else:
            assert champ_suivant in etat_intermediaire["champs_manquants"]
        # Aucune écriture métier avant confirmation explicite.
        assert client.get("/api/candidatures", headers=headers).json()["total"] == 0

    dernier = client.post(
        f"/api/agent/sessions/{sid}/messages",
        json={"contenu": "2030-06-15 10:00"},
        headers=headers,
    )
    assert dernier.status_code == 200, dernier.text
    etat = dernier.json()["session"]
    assert etat["statut"] == "EN_ATTENTE_CONFIRMATION"
    recap = etat["recapitulatif"]
    assert "Informatique" in recap and "15.5/20" in recap and "2030-06-15" in recap
    assert client.get("/api/candidatures", headers=headers).json()["total"] == 0

    # Refus : retour à la collecte, aucune écriture.
    refus = client.post(f"/api/agent/sessions/{sid}/confirmation", json={"confirmer": False}, headers=headers)
    assert refus.status_code == 200
    assert refus.json()["statut"] == "EN_COURS"
    assert client.get("/api/candidatures", headers=headers).json()["total"] == 0

    recap_demande = client.post(f"/api/agent/sessions/{sid}/recapitulatif", headers=headers)
    assert recap_demande.status_code == 200
    assert recap_demande.json()["statut"] == "EN_ATTENTE_CONFIRMATION"

    confirme = client.post(f"/api/agent/sessions/{sid}/confirmation", json={"confirmer": True}, headers=headers)
    assert confirme.status_code == 200, confirme.text
    resultat = confirme.json()
    assert resultat["statut"] == "ENREGISTRE"
    assert resultat["candidature_id"] and resultat["entretien_id"]
    assert client.get("/api/candidatures", headers=headers).json()["total"] == 1

    # Mode réservation seule sur une candidature existante.
    seul = client.post("/api/agent/sessions", json={"candidature_id": resultat["candidature_id"]}, headers=headers)
    assert seul.status_code == 201
    assert seul.json()["mode"] == "RESERVATION_SEULE"

    # Un autre candidat ne peut pas accéder à la session.
    autre = create_user(db_session, "Autre", "autre-ia@test.com", role=UserRole.CANDIDAT)
    h_autre = auth_headers(login_payload(client, autre.email)["access_token"])
    assert client.get(f"/api/agent/sessions/{sid}", headers=h_autre).status_code == 403


def test_question_bank_per_parcours_and_criteria(client: TestClient, db_session) -> None:
    parcours, _, h_cand, h_resp = _setup(client, db_session)

    # Seuls les responsables gèrent la banque.
    assert client.get("/api/entretien-intelligent/questions", headers=h_cand).status_code == 403

    banque = client.get("/api/entretien-intelligent/questions", headers=h_resp)
    assert banque.status_code == 200, banque.text
    questions = banque.json()
    assert len(questions) >= 10
    assert any(q["parcours_id"] == str(parcours.id) for q in questions)
    assert any(q["parcours_id"] is None for q in questions)
    assert all(q["reponse_correcte"] and q["criteres"] and q["difficulte"] in {"FACILE", "MOYEN", "DIFFICILE"} for q in questions)

    filtre = client.get(
        f"/api/entretien-intelligent/questions?parcours_id={parcours.id}&difficulte=FACILE",
        headers=h_resp,
    )
    assert filtre.status_code == 200
    assert all(q["difficulte"] == "FACILE" for q in filtre.json())

    ajout = client.post(
        "/api/entretien-intelligent/questions",
        json={
            "parcours_id": str(parcours.id),
            "competence": "Algorithmique",
            "difficulte": "MOYEN",
            "type_question": "QCM",
            "enonce": "Quelle est la complexité d'une recherche dichotomique ?",
            "options": ["O(log n)", "O(n)", "O(n²)"],
            "reponse_correcte": "O(log n)",
            "explication": "La taille du domaine est divisée par deux à chaque étape.",
        },
        headers=h_resp,
    )
    assert ajout.status_code == 201, ajout.text
    assert ajout.json()["criteres"]["explication"].startswith("La taille")

    invalide = client.post(
        "/api/entretien-intelligent/questions",
        json={
            "competence": "Test", "type_question": "QCM", "enonce": "Question invalide ?",
            "options": ["A", "B"], "reponse_correcte": "C",
        },
        headers=h_resp,
    )
    assert invalide.status_code == 400

    delete = client.delete(f"/api/entretien-intelligent/questions/{ajout.json()['id']}", headers=h_resp)
    assert delete.status_code == 204
    apres = client.get(f"/api/entretien-intelligent/questions?parcours_id={parcours.id}", headers=h_resp).json()
    assert all(q["id"] != ajout.json()["id"] for q in apres)


def test_interactive_interview_progress_and_detailed_report(client: TestClient, db_session) -> None:
    parcours, _, headers, h_resp = _setup(client, db_session)

    start = client.post(
        "/api/entretien-intelligent/sessions",
        json={"parcours_id": str(parcours.id), "nombre_questions": 3},
        headers=headers,
    )
    assert start.status_code == 201, start.text
    etat = start.json()
    sid = etat["id"]
    assert etat["statut"] == "EN_COURS"
    assert etat["index_courant"] == 0
    assert etat["total_questions"] == 3
    assert etat["question"]["numero"] == 1
    assert etat["question"]["competence"]
    assert client.get(f"/api/entretien-intelligent/sessions/{sid}/rapport", headers=headers).status_code == 400

    # Progression conservée après chaque réponse.
    for i in range(2):
        q = client.get(f"/api/entretien-intelligent/sessions/{sid}", headers=headers).json()["question"]
        reponse = "je ne sais pas" if i == 1 else (q["options"][0] if q["options"] else "planning priorite revision objectif regulier")
        r = client.post(f"/api/entretien-intelligent/sessions/{sid}/reponses", json={"reponse": reponse}, headers=headers)
        assert r.status_code == 200, r.text
        etat = r.json()
        assert etat["index_courant"] == i + 1
        assert etat["dernier_feedback"]

    q3 = etat["question"]
    rep3 = q3["options"][0] if q3["options"] else "planning priorite revision objectif regulier"
    fin = client.post(f"/api/entretien-intelligent/sessions/{sid}/reponses", json={"reponse": rep3}, headers=headers)
    assert fin.status_code == 200, fin.text
    assert fin.json()["statut"] == "TERMINE"
    assert fin.json()["question"] is None
    assert client.post(
        f"/api/entretien-intelligent/sessions/{sid}/reponses",
        json={"reponse": "trop tard"},
        headers=headers,
    ).status_code == 409

    rapport = client.get(f"/api/entretien-intelligent/sessions/{sid}/rapport", headers=headers)
    assert rapport.status_code == 200, rapport.text
    data = rapport.json()
    assert 0 <= data["score_global"] <= 100
    assert data["niveau"] in {"DEBUTANT", "INTERMEDIAIRE", "AVANCE", "EXCELLENT", "A_EVALUER"}
    assert len(data["reponses"]) == 3
    assert len(data["detail_par_competence"]) >= 1
    assert len(data["compétences_maîtrisées"]) + len(data["points_a_ameliorer"]) >= 1
    assert data["recommandation"]
    assert any(not r["evaluation_fiable"] for r in data["reponses"])
    assert data["avertissement"] and data["reponses_non_fiables"]
    assert "compétences_maîtrisées" in data and "points_a_ameliorer" in data

    # Le responsable peut consulter le rapport, un autre candidat non.
    assert client.get(f"/api/entretien-intelligent/sessions/{sid}/rapport", headers=h_resp).status_code == 200
    autre = create_user(db_session, "Autre", "autre-test-ia@test.com", role=UserRole.CANDIDAT)
    h_autre = auth_headers(login_payload(client, autre.email)["access_token"])
    assert client.get(f"/api/entretien-intelligent/sessions/{sid}", headers=h_autre).status_code == 403


def test_single_responsable_role_matches_production(client: TestClient, db_session) -> None:
    """En production, un unique role RESPONSABLE cumule les droits académiques et d'entretien."""
    parcours, candidat, h_cand, _ = _setup(client, db_session)
    responsable = create_user(db_session, "Responsable unique", "unique-resp@test.com", role=UserRole.RESPONSABLE)
    h_resp = auth_headers(login_payload(client, responsable.email)["access_token"])

    # Connexion et lecture de la banque + rapport.
    assert login_payload(client, responsable.email)["user"]["role"] == "RESPONSABLE"
    assert client.get("/api/entretien-intelligent/questions", headers=h_resp).status_code == 200

    # Préinscription via l'agent, puis accès et décision par le responsable unique.
    s = client.post("/api/agent/sessions", json={}, headers=h_cand).json()
    sid = s["id"]
    for msg in [
        "Informatique", "+216 20 000 000", "Mathématiques", "15,5",
        "oui", "oui", "2030-06-15 10:00",
    ]:
        assert client.post(f"/api/agent/sessions/{sid}/messages", json={"contenu": msg}, headers=h_cand).status_code == 200
    confirme = client.post(f"/api/agent/sessions/{sid}/confirmation", json={"confirmer": True}, headers=h_cand).json()
    cid, eid = confirme["candidature_id"], confirme["entretien_id"]

    assert client.get(f"/api/candidatures/{cid}", headers=h_resp).status_code == 200
    assert client.get("/api/candidatures", headers=h_resp).json()["total"] == 1
    assert client.patch(f"/api/entretiens/{eid}/approval", json={"approuve": True}, headers=h_resp).status_code == 200
    assert client.get(f"/api/equivalences", headers=h_resp).status_code == 200

    # Entretien intelligent : rapport consultable par le responsable unique.
    ei = client.post(
        "/api/entretien-intelligent/sessions",
        json={"parcours_id": str(parcours.id), "nombre_questions": 2},
        headers=h_cand,
    ).json()
    for _ in range(2):
        q = ei["question"]
        rep = q["options"][0] if q["options"] else "planning priorite revision objectif regulier"
        ei = client.post(
            f"/api/entretien-intelligent/sessions/{ei['id']}/reponses",
            json={"reponse": rep},
            headers=h_cand,
        ).json()
    assert client.get(f"/api/entretien-intelligent/sessions/{ei['id']}/rapport", headers=h_resp).status_code == 200
