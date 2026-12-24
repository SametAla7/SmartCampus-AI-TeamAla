"""Service - Agent guidé connecté aux outils de préinscription et de réservation.

L'agent recueille les informations progressivement, présente un récapitulatif
et demande une confirmation explicite avant tout enregistrement en base.
Les écritures métier délèguent aux services existants (candidature_service,
entretien_service) afin de conserver les mêmes règles de droit et de validation.
"""

import re
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.errors import bad_request, forbidden, not_found
from app.models.agent_session import AgentSession, AgentSessionStatut
from app.models.candidature import Candidature
from app.models.conversation import Conversation
from app.models.parcours import Parcours
from app.models.user import User, UserRole
from app.schemas.agent import AgentSessionCreate, AgentSessionRead
from app.schemas.candidature import CandidatureCreate
from app.schemas.entretien import EntretienCreate
from app.services.candidature_service import create_candidature
from app.services.conversation_service import create_conversation, create_message
from app.services.entretien_service import create_entretien

CHAMPS_REQUIS = (
    "parcours_id",
    "telephone",
    "serie_bac",
    "moyenne_generale",
    "consentement_donnees",
    "consentement_contact",
)
CHAMP_OPTIONNEL = "date_entretien"
TOUS_LES_CHAMPS = CHAMPS_REQUIS + (CHAMP_OPTIONNEL,)

LIBELLES_CHAMPS = {
    "parcours_id": "parcours souhaité",
    "telephone": "numéro de téléphone",
    "serie_bac": "série du baccalauréat",
    "moyenne_generale": "moyenne générale au bac",
    "consentement_donnees": "consentement au traitement des données",
    "consentement_contact": "consentement à être contacté",
    "date_entretien": "date de rendez-vous",
}

MOTS_OUI = {"oui", "yes", "true", "1", "confirme", "confirmer", "valide", "valider", "j'accepte", "accepte", "d'accord", "ok"}
MOTS_NON = {"non", "no", "false", "0", "refuse", "refuser", "je refuse", "annule", "annuler", "corrige", "corriger", "modifie", "modifier"}
MOTS_PASSER = {"plus tard", "passer", "je passe", "pas maintenant", "aucun", "plus tard merci"}


def _normaliser(texte: str) -> str:
    deja_normalise = unicodedata.normalize("NFKD", texte or "")
    sans_accents = "".join(c for c in deja_normalise if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", sans_accents).strip().lower()


def _est_oui(texte: str) -> bool:
    return _normaliser(texte) in MOTS_OUI


def _est_non(texte: str) -> bool:
    return _normaliser(texte) in MOTS_NON


def _parse_bool(texte: str) -> bool:
    normalise = _normaliser(texte)
    if normalise in MOTS_OUI:
        return True
    if normalise in MOTS_NON:
        return False
    raise bad_request("VALEUR_INVALIDE", "Répondez par « oui » ou « non ».")


def _parse_date(texte: str) -> Optional[str]:
    normalise = _normaliser(texte)
    if normalise in MOTS_PASSER or normalise.startswith("plus tard"):
        return None
    valeur = texte.strip().replace("T", " ").replace("/", "-")
    formats = ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d")
    dt = None
    for fmt in formats:
        try:
            dt = datetime.strptime(valeur, fmt)
            break
        except ValueError:
            continue
    if dt is None:
        try:
            dt = datetime.fromisoformat(texte.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise bad_request("VALEUR_INVALIDE", "Date invalide. Utilisez le format AAAA-MM-JJ HH:MM ou dites « plus tard ».") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    if dt <= datetime.now(timezone.utc):
        raise bad_request("VALEUR_INVALIDE", "La date du rendez-vous doit être dans le futur.")
    return dt.isoformat()


def _trouver_parcours(db: Session, valeur: str) -> Parcours:
    brut = valeur.strip()
    parcours = db.query(Parcours).all()
    for item in parcours:
        if str(item.id).lower() == brut.lower():
            return item
    cible = _normaliser(brut)
    for item in parcours:
        if _normaliser(item.nom) == cible:
            return item
    for item in parcours:
        if cible and cible in _normaliser(item.nom):
            return item
    noms = ", ".join(p.nom for p in parcours) or "aucun parcours disponible"
    raise bad_request("VALEUR_INVALIDE", f"Parcours introuvable. Parcours disponibles : {noms}.")


def _valider_champ(db: Session, champ: str, valeur: str):
    if champ not in TOUS_LES_CHAMPS:
        raise bad_request("CHAMP_INCONNU", f"Champ inconnu : {champ}.")
    texte = (valeur or "").strip()
    if not texte:
        raise bad_request("VALEUR_INVALIDE", "La valeur ne peut pas être vide.")

    if champ == "parcours_id":
        return str(_trouver_parcours(db, texte).id)
    if champ == "telephone":
        if not re.fullmatch(r"[+\d\s().-]{8,30}", texte):
            raise bad_request("VALEUR_INVALIDE", "Numéro de téléphone invalide (8 à 15 chiffres attendus).")
        chiffres = re.sub(r"\D", "", texte)
        if not 8 <= len(chiffres) <= 15:
            raise bad_request("VALEUR_INVALIDE", "Numéro de téléphone invalide (8 à 15 chiffres attendus).")
        return texte
    if champ == "serie_bac":
        if not 2 <= len(texte) <= 120:
            raise bad_request("VALEUR_INVALIDE", "Série du bac invalide.")
        return texte
    if champ == "moyenne_generale":
        try:
            note = float(texte.replace(",", "."))
        except ValueError as exc:
            raise bad_request("VALEUR_INVALIDE", "Moyenne invalide : indiquez une note sur 20 (ex. 14,5).") from exc
        if not 0 <= note <= 20:
            raise bad_request("VALEUR_INVALIDE", "La moyenne doit être comprise entre 0 et 20.")
        return f"{note:g}"
    if champ in {"consentement_donnees", "consentement_contact"}:
        return _parse_bool(texte)
    if champ == "date_entretien":
        return _parse_date(texte)
    raise bad_request("CHAMP_INCONNU", f"Champ inconnu : {champ}.")


def _ajouter_messages(db: Session, session: AgentSession, utilisateur: Optional[str], assistant: Optional[str]) -> None:
    if not session.conversation_id:
        return
    conversation = db.query(Conversation).filter(Conversation.id == session.conversation_id).first()
    if conversation is None:
        return
    if utilisateur:
        create_message(db, conversation, session.candidat_id, utilisateur, est_assistant=False)
    if assistant:
        create_message(db, conversation, None, assistant, est_assistant=True)


def _question_suivante(db: Session, session: AgentSession) -> str:
    if session.mode == "RESERVATION_SEULE":
        return "Quelle date souhaitez-vous pour votre rendez-vous d'entretien (AAAA-MM-JJ HH:MM) ?"
    for champ in CHAMPS_REQUIS:
        if champ not in session.donnees:
            return {
                "parcours_id": _question_parcours(db),
                "telephone": "Quel est votre numéro de téléphone ?",
                "serie_bac": "Quelle est votre série du baccalauréat ?",
                "moyenne_generale": "Quelle est votre moyenne générale au bac (sur 20) ?",
                "consentement_donnees": "Consentez-vous au traitement de vos données pour l'étude de votre dossier ? (oui / non)",
                "consentement_contact": "Consentez-vous à être contacté au sujet de votre candidature ? (oui / non)",
            }[champ]
    if CHAMP_OPTIONNEL not in session.donnees:
        return "Souhaitez-vous réserver un rendez-vous d'entretien ? Indiquez une date (AAAA-MM-JJ HH:MM) ou dites « plus tard »."
    return _construire_recapitulatif(db, session)


def _question_parcours(db: Session) -> str:
    parcours = db.query(Parcours).all()
    liste = ", ".join(f"{p.nom} ({p.etablissement.value})" for p in parcours) if parcours else "aucun parcours disponible"
    return f"Quel parcours souhaitez-vous rejoindre ? Disponibles : {liste}."


def _construire_recapitulatif(db: Session, session: AgentSession) -> str:
    donnees = dict(session.donnees)
    lignes = ["Récapitulatif de votre demande :"]
    if session.mode == "PREINSCRIPTION":
        try:
            parcours_id = uuid.UUID(str(donnees.get("parcours_id")))
        except (ValueError, TypeError):
            parcours_id = None
        parcel = db.query(Parcours).filter(Parcours.id == parcours_id).first() if parcours_id else None
        lignes.append(f"- Parcours : {parcel.nom if parcel else 'non renseigné'}")
        lignes.append(f"- Téléphone : {donnees.get('telephone', 'non renseigné')}")
        lignes.append(f"- Série bac : {donnees.get('serie_bac', 'non renseigné')}")
        lignes.append(f"- Moyenne générale : {donnees.get('moyenne_generale', 'non renseignée')}/20")
        lignes.append(f"- Consentement données : {'oui' if donnees.get('consentement_donnees') else 'non'}")
        lignes.append(f"- Consentement contact : {'oui' if donnees.get('consentement_contact') else 'non'}")
    if session.mode == "RESERVATION_SEULE":
        lignes.append(f"- Candidature : {donnees.get('candidature_id')}")
    date_rdv = donnees.get("date_entretien")
    lignes.append(f"- Rendez-vous d'entretien : {date_rdv.replace('T', ' ') if date_rdv else 'non demandé'}")
    lignes.append("Confirmez-vous l'enregistrement ? Répondez « oui » pour valider ou « non » pour modifier une information.")
    return "\n".join(lignes)


def _champs_manquants(session: AgentSession) -> list[str]:
    _required = CHAMPS_REQUIS if session.mode == "PREINSCRIPTION" else ()
    return [champ for champ in _required if champ not in session.donnees]


def _vers_read(session: AgentSession) -> AgentSessionRead:
    return AgentSessionRead(
        id=session.id,
        candidat_id=session.candidat_id,
        conversation_id=session.conversation_id,
        candidature_id=session.candidature_id,
        entretien_id=session.entretien_id,
        statut=session.statut,
        mode=session.mode,
        donnees=dict(session.donnees or {}),
        question_courante=session.question_courante,
        recapitulatif=session.recapitulatif,
        champs_manquants=_champs_manquants(session),
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


def get_session_for_user(db: Session, session_id: uuid.UUID, user: User) -> AgentSession:
    session = db.query(AgentSession).filter(AgentSession.id == session_id).first()
    if session is None:
        raise not_found("AGENT_SESSION_NOT_FOUND", "Session de l'agent introuvable.")
    if session.candidat_id != user.id and user.role != UserRole.ADMINISTRATEUR:
        raise forbidden("FORBIDDEN_AGENT_SESSION", "Accès refusé à cette session.")
    return session


def list_sessions(db: Session, user: User) -> list[AgentSessionRead]:
    query = db.query(AgentSession).order_by(AgentSession.updated_at.desc())
    if user.role != UserRole.ADMINISTRATEUR:
        query = query.filter(AgentSession.candidat_id == user.id)
    return [_vers_read(s) for s in query.all()]


def start_session(db: Session, candidat: User, data: AgentSessionCreate) -> AgentSessionRead:
    if candidat.role != UserRole.CANDIDAT:
        raise forbidden("FORBIDDEN_ROLE", "Seuls les candidats peuvent utiliser l'agent de préinscription.")
    conversation = None
    if data.conversation_id:
        conversation = db.query(Conversation).filter(Conversation.id == data.conversation_id).first()
        if conversation is None:
            raise not_found("CONVERSATION_NOT_FOUND", "Conversation introuvable.")
        if conversation.candidat_id != candidat.id:
            raise forbidden("FORBIDDEN_CONVERSATION_ACCESS", "Accès refusé à cette conversation.")
    else:
        conversation = create_conversation(db, candidat)

    donnees: dict = {}
    mode = "PREINSCRIPTION"
    if data.candidature_id:
        candidature = db.query(Candidature).filter(Candidature.id == data.candidature_id).first()
        if candidature is None:
            raise not_found("CANDIDATURE_NOT_FOUND", "Candidature introuvable.")
        if candidature.candidat_id != candidat.id:
            raise forbidden("FORBIDDEN_CANDIDATURE_ACCESS", "Accès refusé à cette candidature.")
        mode = "RESERVATION_SEULE"
        donnees["candidature_id"] = str(candidature.id)

    session = AgentSession(
        candidat_id=candidat.id,
        conversation_id=conversation.id,
        statut=AgentSessionStatut.EN_COURS,
        mode=mode,
        donnees=donnees,
    )
    db.add(session)
    db.flush()
    session.question_courante = _question_suivante(db, session)
    welcome = (
        "Bonjour ! Je vais vous accompagner pas à pas pour "
        + ("réserver votre rendez-vous d'entretien." if mode == "RESERVATION_SEULE" else "préparer votre préinscription et, si vous le souhaitez, réserver un rendez-vous.")
    )
    _ajouter_messages(db, session, None, f"{welcome}\n{session.question_courante}")
    db.commit()
    db.refresh(session)
    return _vers_read(session)


def set_field(db: Session, session: AgentSession, champ: str, valeur: str, message_utilisateur: Optional[str] = None) -> AgentSessionRead:
    if session.statut in {AgentSessionStatut.ENREGISTRE, AgentSessionStatut.ANNULE}:
        raise bad_request("SESSION_TERMINEE", "Cette session est déjà terminée ; démarrez une nouvelle session.")
    if session.statut == AgentSessionStatut.EN_ATTENTE_CONFIRMATION:
        raise bad_request("CONFIRMATION_REQUISE", "Confirmez ou refusez le récapitulatif avant de modifier une information.")
    value = _valider_champ(db, champ, valeur)
    session.donnees = {**(session.donnees or {}), champ: value}
    db.flush()

    utilisateur = message_utilisateur or f"{LIBELLES_CHAMPS.get(champ, champ)} : {valeur.strip()}"
    if _champs_manquants(session) or (CHAMP_OPTIONNEL not in session.donnees and session.mode == "PREINSCRIPTION"):
        session.question_courante = _question_suivante(db, session)
        assistant = session.question_courante
        db.flush()
        _ajouter_messages(db, session, utilisateur, assistant)
        db.commit()
        db.refresh(session)
        return _vers_read(session)

    session.recapitulatif = _construire_recapitulatif(db, session)
    session.question_courante = "Confirmez-vous l'enregistrement ? (oui / non)"
    session.statut = AgentSessionStatut.EN_ATTENTE_CONFIRMATION
    _ajouter_messages(db, session, utilisateur, session.recapitulatif)
    db.commit()
    db.refresh(session)
    return _vers_read(session)


def request_recap(db: Session, session: AgentSession) -> AgentSessionRead:
    if session.statut in {AgentSessionStatut.ENREGISTRE, AgentSessionStatut.ANNULE}:
        raise bad_request("SESSION_TERMINEE", "Cette session est déjà terminée.")
    manquants = _champs_manquants(session)
    if manquants:
        labels = ", ".join(LIBELLES_CHAMPS.get(c, c) for c in manquants)
        raise bad_request("DOSSIER_INCOMPLET", f"Informations manquantes avant le récapitulatif : {labels}.")
    if session.mode == "PREINSCRIPTION" and CHAMP_OPTIONNEL not in session.donnees:
        raise bad_request("DOSSIER_INCOMPLET", "Indiquez si vous souhaitez un rendez-vous (date ou « plus tard »).")
    session.recapitulatif = _construire_recapitulatif(db, session)
    session.question_courante = "Confirmez-vous l'enregistrement ? (oui / non)"
    session.statut = AgentSessionStatut.EN_ATTENTE_CONFIRMATION
    _ajouter_messages(db, session, None, session.recapitulatif)
    db.commit()
    db.refresh(session)
    return _vers_read(session)


def confirm(db: Session, session: AgentSession, confirmer: bool, message_utilisateur: Optional[str] = None) -> AgentSessionRead:
    if session.statut == AgentSessionStatut.ENREGISTRE:
        return _vers_read(session)
    if session.statut != AgentSessionStatut.EN_ATTENTE_CONFIRMATION:
        raise bad_request("CONFIRMATION_REQUISE", "Le récapitulatif doit d'abord être présenté avant confirmation.")

    if not confirmer:
        session.statut = AgentSessionStatut.EN_COURS
        session.recapitulatif = None
        session.question_courante = (
            "Très bien, aucun enregistrement n'a été effectué. Quelle information souhaitez-vous corriger ? "
            + _question_suivante(db, session)
        )
        _ajouter_messages(db, session, message_utilisateur, session.question_courante)
        db.commit()
        db.refresh(session)
        return _vers_read(session)

    candidat = db.query(User).filter(User.id == session.candidat_id).first()
    if candidat is None:
        raise not_found("USER_NOT_FOUND", "Candidat introuvable.")
    donnees = dict(session.donnees or {})

    if session.mode == "RESERVATION_SEULE":
        candidature = db.query(Candidature).filter(Candidature.id == donnees.get("candidature_id")).first()
        if candidature is None:
            raise not_found("CANDIDATURE_NOT_FOUND", "Candidature introuvable.")
    else:
        candidature = create_candidature(
            db,
            candidat,
            CandidatureCreate(
                parcours_id=uuid.UUID(str(donnees["parcours_id"])),
                telephone=donnees.get("telephone"),
                serie_bac=donnees.get("serie_bac"),
                moyenne_generale=donnees.get("moyenne_generale"),
                consentement_donnees=bool(donnees.get("consentement_donnees")),
                consentement_contact=bool(donnees.get("consentement_contact")),
            ),
        )

    entretien_id = None
    date_rdv = donnees.get("date_entretien")
    if date_rdv:
        entretien = create_entretien(
            db,
            candidature.id,
            candidat,
            EntretienCreate(date=datetime.fromisoformat(date_rdv)),
        )
        entretien_id = entretien.id

    session.candidature_id = candidature.id
    session.entretien_id = entretien_id
    session.statut = AgentSessionStatut.ENREGISTRE
    session.question_courante = "Votre demande a bien été enregistrée."
    session.recapitulatif = (
        "Enregistrement confirmé.\n"
        f"- Candidature : {candidature.id}\n"
        + (f"- Rendez-vous proposé : {date_rdv.replace('T', ' ')} (en attente d'approbation)\n" if entretien_id else "")
        + "Vous pouvez suivre votre dossier depuis votre espace candidat."
    )
    _ajouter_messages(db, session, message_utilisateur, session.recapitulatif)
    db.commit()
    db.refresh(session)
    return _vers_read(session)


def _champ_courant(session: AgentSession) -> Optional[str]:
    for champ in CHAMPS_REQUIS if session.mode == "PREINSCRIPTION" else ():
        if champ not in session.donnees:
            return champ
    if CHAMP_OPTIONNEL not in session.donnees:
        return CHAMP_OPTIONNEL
    return None


def send_message(db: Session, session: AgentSession, contenu: str) -> tuple[AgentSessionRead, str]:
    """Tour de conversation : interpretation guidée sans simulator de LLM."""
    texte = (contenu or "").strip()
    if not texte:
        raise bad_request("MESSAGE_VIDE", "Le message ne peut pas être vide.")

    if session.statut == AgentSessionStatut.ENREGISTRE:
        reponse = "Votre dossier est déjà enregistré. Consultez votre espace candidat pour le suivre."
        _ajouter_messages(db, session, texte, reponse)
        return _vers_read(session), reponse

    if session.statut == AgentSessionStatut.EN_ATTENTE_CONFIRMATION:
        if _est_oui(texte):
            resultat = confirm(db, session, True, message_utilisateur=texte)
            return resultat, resultat.recapitulatif or ""
        if _est_non(texte):
            resultat = confirm(db, session, False, message_utilisateur=texte)
            return resultat, resultat.question_courante
        reponse = "Merci de répondre par « oui » pour confirmer l'enregistrement ou par « non » pour modifier une information."
        _ajouter_messages(db, session, texte, reponse)
        return _vers_read(session), reponse

    normalise = _normaliser(texte)
    if any(mot in normalise for mot in ("recapitulatif", "récapitulatif", "resume", "résumé")):
        resultat = request_recap(db, session)
        return resultat, resultat.recapitulatif or ""

    if normalise.startswith(("modifier ", "corriger ", "changer ")):
        cible = normalise.split(" ", 1)[1]
        for champ, libelle in LIBELLES_CHAMPS.items():
            if _normaliser(libelle) in cible or champ.replace("_", " ") in cible:
                session.donnees = {k: v for k, v in (session.donnees or {}).items() if k != champ}
                db.flush()
                session.question_courante = _question_suivante(db, session)
                reponse = f"D'accord, reprenons le {libelle}. {session.question_courante}"
                _ajouter_messages(db, session, texte, reponse)
                db.commit()
                db.refresh(session)
                return _vers_read(session), reponse
        reponse = "Précisez l'information à modifier (par exemple : « modifier le téléphone »)."
        _ajouter_messages(db, session, texte, reponse)
        return _vers_read(session), reponse

    champ = _champ_courant(session)
    if champ is None:
        resultat = request_recap(db, session)
        return resultat, resultat.recapitulatif or ""

    if champ == "date_entretien" and (normalise in MOTS_OUI and session.mode == "PREINSCRIPTION"):
        reponse = "Indiquez une date et une heure (AAAA-MM-JJ HH:MM), ou dites « plus tard » pour passer cette étape."
        _ajouter_messages(db, session, texte, reponse)
        return _vers_read(session), reponse

    resultat = set_field(db, session, champ, texte, message_utilisateur=texte)
    return resultat, resultat.question_courante
