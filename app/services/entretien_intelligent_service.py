"""Service - Banque de questions, entretien interactif adaptatif et rapport de compétences (SA-78 à SA-80)."""

import re
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.errors import bad_request, conflict, forbidden, not_found
from app.models.candidature import Candidature
from app.models.entretien_intelligent import (
    DifficulteQuestion,
    QuestionEntretien,
    SessionEntretien,
    StatutEntretien,
    TypeQuestion,
)
from app.models.parcours import Parcours
from app.models.user import User, UserRole
from app.schemas.entretien_intelligent import (
    CompetenceResultat,
    EntretienStart,
    QuestionCreate,
    QuestionRead,
    RapportCompetences,
    ReponseDetail,
)

DIFFICULTES = [DifficulteQuestion.FACILE, DifficulteQuestion.MOYEN, DifficulteQuestion.DIFFICILE]
SEUIL_MAITRISE = 70.0


def _normaliser(texte: str) -> str:
    decompose = unicodedata.normalize("NFKD", texte or "")
    sans_accents = "".join(c for c in decompose if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", sans_accents.lower()).strip()


def _mots(texte: str) -> set[str]:
    return set(_normaliser(texte).split())


def _niveau_pour_score(score: float) -> str:
    if score >= 85:
        return "EXCELLENT"
    if score >= SEUIL_MAITRISE:
        return "AVANCE"
    if score >= 45:
        return "INTERMEDIAIRE"
    return "DEBUTANT"


def _prochaine_difficulte(actuelle: DifficulteQuestion, reussi: bool) -> DifficulteQuestion:
    index = DIFFICULTES.index(actuelle)
    if reussi:
        return DIFFICULTES[min(index + 1, len(DIFFICULTES) - 1)]
    return DIFFICULTES[max(index - 1, 0)]


# Banque de référence : critères de notation propres à chaque formation.
# Les questions sans parcours_id sont communes ; les autres sont rattachées
# automatiquement aux parcours IIT / ISB présents en base.
_BANQUE_COMMUNE = [
    ("Raisonnement logique", "FACILE", "QCM", "Si tous les étudiants inscrits en IIT ont un ordinateur, et que Sami est inscrit en IIT, que peut-on conclure ?",
     ["Sami a un ordinateur", "Sami n'a pas d'ordinateur", "On ne peut rien conclure", "Tous les étudiants ont un ordinateur"],
     "Sami a un ordinateur", [], "Application directe d'une implication logique (modus ponens)."),
    ("Raisonnement logique", "MOYEN", "TEXTE", "Expliquez pourquoi une condition « si A alors B » ne permet pas de conclure « si B alors A ».",
     None, "", ["converse", "implication", "necessaire", "suffisant", "contre exemple"],
     "L'implication A=>B n'est pas réversible : B peut être vrai pour une autre raison que A."),
    ("Raisonnement logique", "DIFFICILE", "QCM", "Parmi ces propositions, laquelle est toujours vraie ?",
     ["(A ou non A)", "(A et non A)", "A => non A", "non A => A"],
     "(A ou non A)", [], "Loi du tiers exclu : une proposition ou sa négation est toujours vraie."),
    ("Expression et communication", "FACILE", "TEXTE", "En deux ou trois phrases, présentez votre projet d'études et votre motivation.",
     None, "", ["objectif", "motivation", "parcours", "projet", "avenir"],
     "Une réponse claire doit mentionner un objectif, une motivation et un lien avec le parcours."),
    ("Expression et communication", "MOYEN", "TEXTE", "Comment structurer une présentation orale de votre dossier de candidature ?",
     None, "", ["introduction", "plan", "argument", "conclusion", "exemple"],
     "Attendu : introduction, plan logique, arguments appuyés par des exemples, conclusion."),
    ("Expression et communication", "DIFFICILE", "TEXTE", "Comment adapter votre discours face à un jury qui conteste la pertinence de votre parcours ?",
     None, "", ["ecoute", "argument", "objection", "exemple", "coherence"],
     "Attendu : écoute active, reformulation de l'objection, arguments factuels et exemples concrets."),
    ("Autonomie et méthode", "FACILE", "TEXTE", "Décrivez une méthode simple pour organiser votre révision avant un examen.",
     None, "", ["planning", "priorite", "revision", "objectif", "regulier"],
     "Attendu : planning, priorisation, régularité et objectifs précis."),
    ("Autonomie et méthode", "MOYEN", "QCM", "Quelle est la première étape d'une résolution de problème structurée ?",
     ["Formuler clairement le problème", "Chercher une solution au hasard", "Copier une solution existante", "Abandonner le problème"],
     "Formuler clairement le problème", [], "On ne peut résoudre correctement qu'un problème préalablement formulé."),
    ("Autonomie et méthode", "DIFFICILE", "TEXTE", "Comment vérifier que la solution trouvée à un problème répond réellement au besoin initial ?",
     None, "", ["critere", "test", "validation", "contrainte", "verifier"],
     "Attendu : confronter la solution aux critères et contraintes initiaux, puis la tester."),
]

_BANQUE_IIT = [
    ("Algorithmique et programmation", "FACILE", "QCM", "Quelle structure permet de parcourir une liste d'éléments sans connaître sa taille à l'avance ?",
     ["Une boucle while ou for", "Une seule affectation", "Un commentaire", "Une constante"],
     "Une boucle while ou for", [], "Une boucle itère sur les éléments jusqu'à remplir sa condition d'arrêt."),
    ("Algorithmique et programmation", "MOYEN", "QCM", "Quelle est la complexité d'une recherche linéaire dans un tableau de n éléments ?",
     ["O(1)", "O(log n)", "O(n)", "O(n²)"],
     "O(n)", [], "Dans le pire cas, chaque élément doit être examiné : complexité linéaire O(n)."),
    ("Algorithmique et programmation", "DIFFICILE", "TEXTE", "Expliquez la différence entre récursivité et itération, et donnez un risque de la récursivité.",
     None, "", ["appel", "boucle", "pile", " termination ".strip(), "rappel", "base"],
     "Attendu : la récursivité s'appelle elle-même avec un cas de base, l'itération utilise une boucle ; risque de débordement de pile ou d'absence de cas de base."),
    ("Mathématiques", "FACILE", "QCM", "Combien vaut la dérivée de f(x) = x² ?",
     ["2x", "x", "x²/2", "2"], "2x", [], "Dérivée de x^n = n*x^(n-1), donc 2x."),
    ("Mathématiques", "MOYEN", "QCM", "Si f(x) = 3x + 2, quelle est la solution de f(x) = 11 ?",
     ["x = 3", "x = 4", "x = 5", "x = 9"], "x = 3", [], "3x + 2 = 11 => 3x = 9 => x = 3."),
    ("Mathématiques", "DIFFICILE", "TEXTE", "Qu'est-ce qu'une matrice inversible et quelle condition sur son déterminant doit-elle vérifier ?",
     None, "", ["determinant", "non nul", "invers", "identite", "carree"],
     "Attendu : matrice carrée dont le déterminant est non nul, admettant une matrice inverse donnant l'identité."),
    ("Bases de données", "FACILE", "QCM", "Quelle clé identifie de façon unique chaque ligne d'une table ?",
     ["La clé primaire", "La clé étrangère", "Un index simple", "Le nom de la table"],
     "La clé primaire", [], "La clé primaire garantit l'unicité et l'identification de chaque enregistrement."),
    ("Bases de données", "MOYEN", "QCM", "Quelle commande SQL permet de récupérer les lignes d'une table selon une condition ?",
     ["SELECT ... WHERE", "INSERT ... INTO", "UPDATE ... SET", "DELETE FROM"],
     "SELECT ... WHERE", [], "SELECT interroge les données et WHERE filtre les lignes."),
    ("Bases de données", "DIFFICILE", "TEXTE", "À quoi sert une jointure entre deux tables relationnelles et quel rôle joue la clé étrangère ?",
     None, "", ["jointure", "cle etrangere", "cle primaire", "relation", "combine", "lignes"],
     "Attendu : combiner des lignes liées entre tables via une clé étrangère référençant une clé primaire."),
    ("Réseaux et systèmes", "FACILE", "QCM", "Que signifie l'acronyme HTTP ?",
     ["HyperText Transfer Protocol", "High Transmission Text Process", "Host Text Transfer Program", "Hyperlink Transfer Type"],
     "HyperText Transfer Protocol", [], "HTTP est le protocole de transfert hypertexte du web."),
    ("Réseaux et systèmes", "MOYEN", "QCM", "Quel protocole sécurise les échanges HTTP par chiffrement ?",
     ["HTTPS (TLS/SSL)", "FTP", "SMTP", "DNS"],
     "HTTPS (TLS/SSL)", [], "HTTPS ajoute une couche TLS/SSL au-dessus de HTTP."),
    ("Réseaux et systèmes", "DIFFICILE", "TEXTE", "Décrivez le rôle du DNS et ce qui se passe lorsqu'un nom de domaine ne résout pas.",
     None, "", ["dns", "adresse", "ip", "resolution", "serveur", "nom"],
     "Attendu : le DNS traduit un nom de domaine en adresse IP ; en cas d'échec de résolution, la connexion ne peut pas être établie par nom."),
]

_BANQUE_ISB = [
    ("Gestion et management", "FACILE", "QCM", "Que désigne la délégation dans une équipe de projet ?",
     ["Confier une tâche et la responsabilité associée", "Faire tout soi-même", "Supprimer une tâche", "Réunir toute l'équipe"],
     "Confier une tâche et la responsabilité associée", [], "Déléguer transfert à la fois l'exécution et la responsabilité d'un lot."),
    ("Gestion et management", "MOYEN", "TEXTE", "Comment définir un objectif SMART ? Donnez-en les composantes.",
     None, "", ["specifique", "mesurable", "atteignable", "pertinent", "temporel", "delai"],
     "Attendu : Spécifique, Mesurable, Atteignable, Pertinent, Temporellement défini."),
    ("Gestion et management", "DIFFICILE", "TEXTE", "Comment arbitrer entre deux projets concurrents disposant du même budget ?",
     None, "", ["priorite", "critere", "rentabilite", "risque", "objectif", "impact"],
     "Attendu : fixer des critères explicites (impact sur les objectifs, rentabilité, risques, échéances) et justifier l'arbitrage."),
    ("Économie et finance", "FACILE", "QCM", "Quelle est la définition du chiffre d'affaires ?",
     ["Le total des ventes hors taxes", "Le bénéfice net", "Les charges de l'entreprise", "La trésorerie disponible"],
     "Le total des ventes hors taxes", [], "Le chiffre d'affaires correspond au volume des ventes HT sur une période."),
    ("Économie et finance", "MOYEN", "QCM", "Si une entreprise a un chiffre d'affaires de 100 000 € et des charges de 80 000 €, quel est son résultat ?",
     ["20 000 €", "80 000 €", "100 000 €", "180 000 €"], "20 000 €", [], "Résultat = produits - charges = 100 000 - 80 000 = 20 000 €."),
    ("Économie et finance", "DIFFICILE", "TEXTE", "Expliquez la différence entre bénéfice comptable et trésorerie.",
     None, "", ["encaissement", "decaissement", "facturation", "comptabilite", "liquidite", "delai"],
     "Attendu : le bénéfice suit la comptabilité d'engagement (facturation), la trésorerie suit les encaissements et décaissements réels."),
    ("Marketing et analyse de marché", "FACILE", "QCM", "Que représente le segmentation de marché ?",
     ["Diviser les clients en groupes homogènes", "Fixer le prix de vente", "Augmenter la production", "Choisir un fournisseur"],
     "Diviser les clients en groupes homogènes", [], "La segmentation regroupe les consommateurs aux besoins similaires."),
    ("Marketing et analyse de marché", "MOYEN", "TEXTE", "Citez les 4 P du mix marketing et précisez brièvement l'un d'eux.",
     None, "", ["produit", "prix", "distribution", "promotion", "place", "communication"],
     "Attendu : Produit, Prix, Place/Distribution, Promotion/Communication, avec une brève explication."),
    ("Marketing et analyse de marché", "DIFFICILE", "TEXTE", "Comment une entreprise peut-elle évaluer la pertinence d'un nouveau positionnement ?",
     None, "", ["etude", "client", "concurrence", "donnee", "test", "valeur"],
     "Attendu : étude de marché, analyse de la concurrence, test auprès des clients cibles et suivi d'indicateurs de performance."),
    ("Expression professionnelle", "FACILE", "QCM", "Quel élément est indispensable dans un courriel professionnel ?",
     ["Un objet clair et une formule de politesse", "Un message sans signature", "Des majuscules partout", "Aucune ponctuation"],
     "Un objet clair et une formule de politesse", [], "Clarté de l'objet et courtoisie sont essentielles en communication professionnelle."),
    ("Expression professionnelle", "MOYEN", "TEXTE", "Comment rédiger un compte rendu de réunion efficace ?",
     None, "", ["date", "participant", "decision", "action", "responsable", "echeance"],
     "Attendu : date et participants, points discutés, décisions, actions à réaliser avec responsables et échéances."),
    ("Expression professionnelle", "DIFFICILE", "TEXTE", "Comment présenter un plan d'action à une direction qui demande des résultats rapides ?",
     None, "", ["priorite", "indicateur", "delai", "impact", "risque", "etape"],
     "Attendu : prioriser les actions à fort impact, fixer des délais courts et des indicateurs mesurables, mentionner les risques."),
]


def seed_question_bank(db: Session) -> int:
    """Alimente la banque par défaut une seule fois (création de tables ou base vide)."""
    if db.query(QuestionEntretien.id).first() is not None:
        return 0
    parcours_list = db.query(Parcours).all()
    creees = 0

    def _ajouter(parcours_id: Optional[uuid.UUID], spec: tuple) -> None:
        nonlocal creees
        competence, difficulte, type_q, enonce, options, reponse, mots_cles, explication = spec
        db.add(
            QuestionEntretien(
                parcours_id=parcours_id,
                competence=competence,
                difficulte=DifficulteQuestion(difficulte),
                type_question=TypeQuestion(type_q),
                enonce=enonce,
                options=options,
                reponse_correcte=reponse or explication,
                criteres={"mots_cles": mots_cles, "explication": explication, "seuil": 0.5},
                active=True,
            )
        )
        creees += 1

    for spec in _BANQUE_COMMUNE:
        _ajouter(None, spec)
    for parcours in parcours_list:
        nom = _normaliser(parcours.nom)
        if any(m in nom for m in ("informatique", "genie", "logiciel", "data", "reseau", "iit")):
            banque = _BANQUE_IIT
        elif any(m in nom for m in ("business", "gestion", "commerce", "marketing", "finance", "isb", "management")):
            banque = _BANQUE_ISB
        else:
            banque = _BANQUE_IIT[:6] + _BANQUE_ISB[:6]
        for spec in banque:
            _ajouter(parcours.id, spec)
    if creees:
        db.commit()
    return creees


def _verifier_acces_banque(user: User) -> None:
    if user.role not in {UserRole.ADMINISTRATEUR, UserRole.RESPONSABLE_ACADEMIQUE, UserRole.RESPONSABLE_ENTRETIEN}:
        raise forbidden("FORBIDDEN_ROLE", "Seul un responsable ou un administrateur peut gérer la banque de questions.")


def list_questions(
    db: Session,
    user: User,
    parcours_id: Optional[uuid.UUID] = None,
    competence: Optional[str] = None,
    difficulte: Optional[DifficulteQuestion] = None,
) -> list[dict]:
    _verifier_acces_banque(user)
    seed_question_bank(db)
    query = db.query(QuestionEntretien).filter(QuestionEntretien.active.is_(True))
    if parcours_id:
        query = query.filter((QuestionEntretien.parcours_id == parcours_id) | (QuestionEntretien.parcours_id.is_(None)))
    if competence:
        query = query.filter(QuestionEntretien.competence.ilike(f"%{competence}%"))
    if difficulte:
        query = query.filter(QuestionEntretien.difficulte == difficulte)
    questions = query.order_by(QuestionEntretien.competence, QuestionEntretien.difficulte).all()
    return [
        {
            "id": q.id,
            "parcours_id": q.parcours_id,
            "competence": q.competence,
            "difficulte": q.difficulte,
            "type_question": q.type_question,
            "enonce": q.enonce,
            "options": q.options,
            "reponse_correcte": q.reponse_correcte,
            "criteres": q.criteres,
            "active": q.active,
            "created_at": q.created_at,
        }
        for q in questions
    ]


def create_question(db: Session, user: User, data: QuestionCreate) -> dict:
    _verifier_acces_banque(user)
    if data.parcours_id:
        if db.query(Parcours).filter(Parcours.id == data.parcours_id).first() is None:
            raise not_found("PARCOURS_NOT_FOUND", "Parcours introuvable.")
    if data.type_question == TypeQuestion.QCM:
        if not data.options or len(data.options) < 2:
            raise bad_request("OPTIONS_REQUISES", "Une question QCM doit proposer au moins deux options.")
        options_normalisees = {_normaliser(o) for o in data.options}
        if _normaliser(data.reponse_correcte) not in options_normalisees:
            raise bad_request("REPONSE_INVALIDE", "La réponse de référence doit figurer parmi les options.")
    criteres = {
        "mots_cles": data.mots_cles,
        "explication": data.explication or "",
        "seuil": 0.5,
    }
    question = QuestionEntretien(
        parcours_id=data.parcours_id,
        competence=data.competence,
        difficulte=data.difficulte,
        type_question=data.type_question,
        enonce=data.enonce,
        options=data.options if data.type_question == TypeQuestion.QCM else None,
        reponse_correcte=data.reponse_correcte,
        criteres=criteres,
        active=True,
    )
    db.add(question)
    db.commit()
    db.refresh(question)
    return {
        "id": question.id,
        "parcours_id": question.parcours_id,
        "competence": question.competence,
        "difficulte": question.difficulte,
        "type_question": question.type_question,
        "enonce": question.enonce,
        "options": question.options,
        "reponse_correcte": question.reponse_correcte,
        "criteres": question.criteres,
        "active": question.active,
        "created_at": question.created_at,
    }


def deactivate_question(db: Session, user: User, question_id: uuid.UUID) -> None:
    _verifier_acces_banque(user)
    question = db.query(QuestionEntretien).filter(QuestionEntretien.id == question_id).first()
    if question is None:
        raise not_found("QUESTION_NOT_FOUND", "Question introuvable.")
    question.active = False
    db.commit()


def _pool_questions(db: Session, parcours_id: uuid.UUID) -> list[QuestionEntretien]:
    seed_question_bank(db)
    return (
        db.query(QuestionEntretien)
        .filter(
            QuestionEntretien.active.is_(True),
            (QuestionEntretien.parcours_id == parcours_id) | (QuestionEntretien.parcours_id.is_(None)),
        )
        .all()
    )


def _choisir_question(
    pool: list[QuestionEntretien],
    deja_utilisees: set[uuid.UUID],
    difficulte: DifficulteQuestion,
    derniere_competence: Optional[str],
) -> QuestionEntretien:
    restantes = [q for q in pool if q.id not in deja_utilisees]
    if not restantes:
        raise bad_request("BANQUE_EPUISEE", "Aucune question disponible pour poursuivre l'entretien.")
    cible = DIFFICULTES.index(difficulte)
    restantes.sort(
        key=lambda q: (
            abs(DIFFICULTES.index(q.difficulte) - cible),
            1 if q.competence == derniere_competence else 0,
            str(q.id),
        )
    )
    return restantes[0]


def _vers_question_read(question: QuestionEntretien, index: int, total: int) -> QuestionRead:
    return QuestionRead(
        id=question.id,
        competence=question.competence,
        difficulte=question.difficulte,
        type_question=question.type_question,
        enonce=question.enonce,
        options=question.options,
        numero=index + 1,
        total=total,
    )


def start_session(db: Session, candidat: User, data: EntretienStart) -> dict:
    if candidat.role != UserRole.CANDIDAT:
        raise forbidden("FORBIDDEN_ROLE", "Seuls les candidats peuvent passer l'entretien de niveau.")
    parcours = db.query(Parcours).filter(Parcours.id == data.parcours_id).first()
    if parcours is None:
        raise not_found("PARCOURS_NOT_FOUND", "Parcours introuvable.")
    if data.candidature_id:
        candidature = db.query(Candidature).filter(Candidature.id == data.candidature_id).first()
        if candidature is None:
            raise not_found("CANDIDATURE_NOT_FOUND", "Candidature introuvable.")
        if candidature.candidat_id != candidat.id:
            raise forbidden("FORBIDDEN_CANDIDATURE_ACCESS", "Accès refusé à cette candidature.")

    pool = _pool_questions(db, parcours.id)
    if len(pool) < 2:
        raise bad_request("BANQUE_INSUFFISANTE", "La banque de questions ne contient pas assez de questions pour ce parcours.")

    session = SessionEntretien(
        candidat_id=candidat.id,
        parcours_id=parcours.id,
        candidature_id=data.candidature_id,
        statut=StatutEntretien.EN_COURS,
        difficulte_courante=DifficulteQuestion.MOYEN,
        question_ids=[],
        reponses=[],
    )
    db.add(session)
    db.flush()

    # Sélection initiale équilibrée : on alterne difficultés et compétences.
    selection: list[QuestionEntretien] = []
    utilisees: set[uuid.UUID] = set()
    ordre_difficulte = [
        DifficulteQuestion.FACILE,
        DifficulteQuestion.MOYEN,
        DifficulteQuestion.DIFFICILE,
    ]
    for i in range(min(data.nombre_questions, len(pool))):
        pref = ordre_difficulte[i % 3] if i < 3 else session.difficulte_courante
        q = _choisir_question(pool, utilisees, pref, selection[-1].competence if selection else None)
        selection.append(q)
        utilisees.add(q.id)

    session.question_ids = [str(q.id) for q in selection]
    db.commit()
    db.refresh(session)
    return _vers_state(db, session)


def get_session_for_user(db: Session, session_id: uuid.UUID, user: User) -> SessionEntretien:
    session = db.query(SessionEntretien).filter(SessionEntretien.id == session_id).first()
    if session is None:
        raise not_found("ENTRETIEN_SESSION_NOT_FOUND", "Session d'entretien introuvable.")
    if session.candidat_id != user.id and user.role not in {
        UserRole.ADMINISTRATEUR,
        UserRole.RESPONSABLE_ACADEMIQUE,
        UserRole.RESPONSABLE_ENTRETIEN,
    }:
        raise forbidden("FORBIDDEN_ENTRETIEN_ACCESS", "Accès refusé à cet entretien.")
    return session


def list_sessions(db: Session, user: User) -> list[dict]:
    query = db.query(SessionEntretien).order_by(SessionEntretien.date_debut.desc())
    if user.role == UserRole.CANDIDAT:
        query = query.filter(SessionEntretien.candidat_id == user.id)
    return [_vers_state(db, s) for s in query.all()]


def _as_uuid(value) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return uuid.UUID(int=0)


def _vers_state(db: Session, session: SessionEntretien, dernier_feedback: Optional[str] = None) -> dict:
    total = len(session.question_ids or [])
    index = len(session.reponses or [])
    question = None
    if session.statut == StatutEntretien.EN_COURS and index < total:
        q = db.query(QuestionEntretien).filter(QuestionEntretien.id == _as_uuid(session.question_ids[index])).first()
        if q:
            question = _vers_question_read(q, index, total)
    rapport = None
    if session.rapport:
        rapport = _vers_rapport(session)
    return {
        "id": session.id,
        "candidat_id": session.candidat_id,
        "parcours_id": session.parcours_id,
        "candidature_id": session.candidature_id,
        "statut": session.statut,
        "difficulte_courante": session.difficulte_courante,
        "index_courant": index,
        "total_questions": total,
        "question": question,
        "dernier_feedback": dernier_feedback,
        "score_global": session.score_global,
        "niveau_resultat": session.niveau_resultat,
        "rapport": rapport,
    }


def _evaluer(question: QuestionEntretien, reponse: str) -> tuple[bool, float, str, bool, Optional[str]]:
    """Compare la réponse aux critères et signale toute évaluation non fiable (SA-80)."""
    donnee = (reponse or "").strip()
    attendue = question.reponse_correcte
    criteres = question.criteres or {}
    explication = criteres.get("explication") or ""

    if question.type_question == TypeQuestion.QCM:
        choix = donnee
        if donnee.isdigit() and question.options:
            idx = int(donnee) - 1
            if 0 <= idx < len(question.options):
                choix = question.options[idx]
        options_norm = {_normaliser(o) for o in (question.options or [])}
        if _normaliser(choix) not in options_norm:
            return (
                False,
                0.0,
                "Réponse hors des options proposées : impossible de la comparer de façon fiable aux critères.",
                False,
                "La réponse ne correspond à aucune option proposée.",
            )
        correct = _normaliser(choix) == _normaliser(attendue)
        score = 1.0 if correct else 0.0
        feedback = explication or (f"Bonne réponse : {attendue}." if correct else f"Réponse attendue : {attendue}.")
        return correct, score, feedback, True, None

    mots_reponse = _mots(donnee)
    if len(mots_reponse) < 4 or len(donnee) < 15 or _normaliser(donnee) in {"je ne sais pas", "aucune idee", "nsp", "a"}:
        return (
            False,
            0.0,
            "Réponse trop courte ou non exploitable : impossible d'évaluer les compétences de façon fiable.",
            False,
            "Réponse trop courte ou non exploitable (moins de 4 mots significatifs).",
        )

    mots_cles = criteres.get("mots_cles") or _mots(attendue)
    attendus_uniques = {_normaliser(m) for m in mots_cles if _normaliser(m)}
    if not attendus_uniques:
        correct = _normaliser(donnee) == _normaliser(attendue)
        return correct, (1.0 if correct else 0.0), explication or f"Réponse attendue : {attendue}.", True, None
    # Chaque mot-clé attendu est potentiellement une expression de plusieurs mots.
    norm_donnee = _normaliser(donnee)
    trouves = [m for m in attendus_uniques if m in norm_donnee]
    ratio = len(trouves) / len(attendus_uniques)
    seuil = float(criteres.get("seuil", 0.5))
    correct = ratio >= seuil
    manquants = [m for m in attendus_uniques if m not in trouves]
    fiable = True
    motif = None
    if not explication:
        explication = f"Réponse attendue : {attendue}."
    complement = f" Éléments à developper : {', '.join(manquants)}." if manquants else ""
    return correct, round(ratio, 2), explication + complement, fiable, motif


def _vers_rapport(session: SessionEntretien) -> RapportCompetences:
    details = [ReponseDetail(**item) for item in (session.reponses or [])]
    fiables = [d for d in details if d.evaluation_fiable]
    par_competence: dict[str, list[float]] = {}
    non_fiables_par_competence: dict[str, int] = {}
    for item in fiables:
        par_competence.setdefault(item.competence, []).append(item.score)
    for item in details:
        if not item.evaluation_fiable:
            non_fiables_par_competence[item.competence] = non_fiables_par_competence.get(item.competence, 0) + 1
    competences = [
        CompetenceResultat(
            competence=nom,
            score=round(sum(scores) / len(scores) * 100, 1),
            niveau=_niveau_pour_score(sum(scores) / len(scores) * 100),
            nombre_questions=len(scores),
            reponses_non_fiables=non_fiables_par_competence.get(nom, 0),
        )
        for nom, scores in par_competence.items()
    ]
    signaux = [
        f"{d.enonce} : {d.motif_incertitude}"
        for d in details
        if not d.evaluation_fiable and d.motif_incertitude
    ]
    return RapportCompetences(
        session_id=session.id,
        parcours_id=session.parcours_id,
        score_global=session.score_global or 0.0,
        niveau=session.niveau_resultat or "DEBUTANT",
        compétences_maîtrisées=[c.competence for c in competences if c.score >= SEUIL_MAITRISE],
        points_a_ameliorer=[c.competence for c in competences if c.score < SEUIL_MAITRISE],
        detail_par_competence=competences,
        recommandation=(session.rapport or {}).get("recommandation", ""),
        reponses=details,
        reponses_non_fiables=signaux,
        avertissement=(
            f"{len(signaux)} réponse(s) n'ont pas pu être évaluées de façon fiable et nécessitent une relecture humaine."
            if signaux else None
        ),
        date_fin=session.date_fin,
    )


def _finaliser(db: Session, session: SessionEntretien) -> dict:
    details = [ReponseDetail(**item) for item in (session.reponses or [])]
    fiables = [d for d in details if d.evaluation_fiable]
    score_global = round(sum(d.score for d in fiables) / len(fiables) * 100, 1) if fiables else 0.0
    niveau = _niveau_pour_score(score_global) if fiables else "A_EVALUER"
    par_competence: dict[str, list[float]] = {}
    for d in fiables:
        par_competence.setdefault(d.competence, []).append(d.score)
    moyennes = {c: sum(s) / len(s) * 100 for c, s in par_competence.items()}
    maitrisees = [c for c, v in moyennes.items() if v >= SEUIL_MAITRISE]
    a_ameliorer = sorted([c for c, v in moyennes.items() if v < SEUIL_MAITRISE], key=lambda c: moyennes[c])
    non_fiables = [d for d in details if not d.evaluation_fiable]
    alerte = (
        f" Attention : {len(non_fiables)} réponse(s) impossible(s) à évaluer de façon fiable, à faire vérifier par un responsable."
        if non_fiables else ""
    )
    if not fiables:
        recommandation = "Aucune réponse exploitable : l'entretien doit être repassé ou réévalué par un responsable." + alerte
    elif niveau in {"EXCELLENT", "AVANCE"}:
        recommandation = (
            f"Très bon niveau global ({score_global}/100). Compétences solides : {', '.join(maitrisees) or 'l ensemble du programme'}."
            + (f" Pour progresser encore, approfondissez : {', '.join(a_ameliorer)}." if a_ameliorer else "")
            + alerte
        )
    elif niveau == "INTERMEDIAIRE":
        recommandation = (
            f"Niveau intermédiaire ({score_global}/100). Vous maîtrisez : {', '.join(maitrisees) or 'certaines bases'}."
            + (f" Priorité de travail : {', '.join(a_ameliorer)}." if a_ameliorer else "")
            + alerte
        )
    else:
        recommandation = (
            f"Niveau débutant ({score_global}/100). Un renforcement est recommandé avant l'admission"
            + (f", en commençant par : {', '.join(a_ameliorer or moyennes.keys())}." if moyennes else ".")
            + alerte
        )
    session.statut = StatutEntretien.TERMINE
    session.score_global = score_global
    session.niveau_resultat = niveau
    session.rapport = {"recommandation": recommandation}
    session.date_fin = datetime.now(timezone.utc)
    db.commit()
    db.refresh(session)
    return _vers_state(db, session)


def submit_answer(db: Session, session: SessionEntretien, reponse: str) -> dict:
    if session.statut != StatutEntretien.EN_COURS:
        raise conflict("ENTRETIEN_DEJA_TERMINE", "Cet entretien est déjà terminé ; consultez votre rapport.")
    index = len(session.reponses or [])
    total = len(session.question_ids or [])
    if index >= total:
        return _finaliser(db, session)
    question = db.query(QuestionEntretien).filter(QuestionEntretien.id == _as_uuid(session.question_ids[index])).first()
    if question is None:
        raise not_found("QUESTION_NOT_FOUND", "Question introuvable dans la banque.")
    correct, score, feedback, fiable, motif = _evaluer(question, reponse)
    reponse_detaillee = ReponseDetail(
        question_id=question.id,
        enonce=question.enonce,
        competence=question.competence,
        difficulte=question.difficulte,
        reponse_donnee=reponse.strip(),
        reponse_attendue=question.reponse_correcte,
        correct=correct,
        score=score,
        feedback=feedback,
        evaluation_fiable=fiable,
        motif_incertitude=motif,
    )
    session.reponses = [*(session.reponses or []), reponse_detaillee.model_dump(mode="json")]
    if fiable:
        session.difficulte_courante = _prochaine_difficulte(
            DifficulteQuestion(session.difficulte_courante.value), score >= 0.75
        )
    db.commit()
    db.refresh(session)
    if len(session.reponses) >= total:
        etat = _finaliser(db, session)
        etat["dernier_feedback"] = feedback
        return etat
    return _vers_state(db, session, dernier_feedback=feedback)


def get_report(db: Session, session_id: uuid.UUID, user: User) -> RapportCompetences:
    session = get_session_for_user(db, session_id, user)
    if session.statut != StatutEntretien.TERMINE:
        raise bad_request("RAPPORT_INDISPONIBLE", "Le rapport sera disponible à la fin de l'entretien.")
    return _vers_rapport(session)
