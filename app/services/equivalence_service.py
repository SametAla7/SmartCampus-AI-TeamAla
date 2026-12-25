"""Service - Pre-analyse des equivalences academiques."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.errors import bad_request, forbidden, not_found
from app.models.candidature import Candidature
from app.models.equivalence import (
    CorrespondanceEquivalence,
    CorrespondanceStatut,
    DemandeEquivalence,
    EquivalenceStatut,
    MatiereEquivalence,
)
from app.models.parcours import Parcours
from app.models.user import ROLES_RESPONSABLE_ACADEMIQUE, User, UserRole

# Referentiel simple de matieres cibles par nom de parcours (extensible).
PARCOURS_SUBJECTS: dict[str, list[str]] = {
    "informatique": ["Algorithmique", "Programmation", "Bases de donnees", "Reseaux", "Mathematiques", "Systemes", "Genie logiciel"],
    "genie logiciel": ["Algorithmique", "Programmation", "Bases de donnees", "Architecture logicielle", "Tests", "DevOps", "Mathematiques"],
    "business": ["Comptabilite", "Marketing", "Finance", "Management", "Economie", "Statistiques", "Communication"],
    "gestion": ["Comptabilite", "Marketing", "Finance", "Management", "Economie", "Droit", "Communication"],
}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    tokens = [t for t in re.split(r"[^a-z0-9]+", text) if len(t) > 2]
    return " ".join(tokens)


def _similarity(a: str, b: str) -> float:
    ta, tb = set(_norm(a).split()), set(_norm(b).split())
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    union = len(ta | tb)
    base = inter / union
    # bonus si un nom contient l'autre
    na, nb = _norm(a), _norm(b)
    if na and nb and (na in nb or nb in na):
        base = max(base, 0.85)
    return base


def _target_subjects(parcours: Parcours) -> list[str]:
    name = _norm(parcours.nom)
    for key, subjects in PARCOURS_SUBJECTS.items():
        if key in name:
            return subjects
    # fallback generique base sur l'etablissement/nom
    return ["Mathematiques", "Communication", "Projet professionnel", "Methodologie", "Informatique", "Gestion"]


def create_demande(db: Session, candidat: User, data) -> DemandeEquivalence:
    if candidat.role != UserRole.CANDIDAT:
        raise forbidden("FORBIDDEN_ROLE", "Seul un candidat peut creer une demande d'equivalence.")
    parcours = db.query(Parcours).filter(Parcours.id == data.parcours_cible_id).first()
    if parcours is None:
        raise not_found("PARCOURS_NOT_FOUND", "Parcours cible introuvable.")
    if data.candidature_id is not None:
        candidature = db.query(Candidature).filter(Candidature.id == data.candidature_id).first()
        if candidature is None or candidature.candidat_id != candidat.id:
            raise not_found("CANDIDATURE_NOT_FOUND", "Candidature introuvable.")
    demande = DemandeEquivalence(
        candidat_id=candidat.id,
        candidature_id=data.candidature_id,
        parcours_cible_id=data.parcours_cible_id,
        etablissement_origine=data.etablissement_origine,
        formation_origine=data.formation_origine,
        statut=EquivalenceStatut.SOUMISE,
    )
    db.add(demande)
    db.flush()
    for m in data.matieres:
        db.add(MatiereEquivalence(
            demande_id=demande.id,
            nom_matiere=m.nom_matiere,
            note=m.note,
            credits=m.credits,
            heures=m.heures,
            description=m.description,
        ))
    db.commit()
    db.refresh(demande)
    return demande


def _get_demande(db: Session, demande_id: UUID) -> DemandeEquivalence:
    demande = db.query(DemandeEquivalence).filter(DemandeEquivalence.id == demande_id).first()
    if demande is None:
        raise not_found("EQUIVALENCE_NOT_FOUND", "Demande d'equivalence introuvable.")
    return demande


def get_for_user(db: Session, demande_id: UUID, user: User) -> DemandeEquivalence:
    demande = _get_demande(db, demande_id)
    if user.role == UserRole.CANDIDAT and demande.candidat_id != user.id:
        raise forbidden("FORBIDDEN_EQUIVALENCE_ACCESS", "Acces refuse a cette demande.")
    if user.role not in {UserRole.CANDIDAT, *ROLES_RESPONSABLE_ACADEMIQUE, UserRole.ADMINISTRATEUR}:
        raise forbidden("FORBIDDEN_ROLE", "Role non autorise.")
    return demande


def list_for_user(db: Session, user: User) -> list[DemandeEquivalence]:
    q = db.query(DemandeEquivalence)
    if user.role == UserRole.CANDIDAT:
        q = q.filter(DemandeEquivalence.candidat_id == user.id)
    elif user.role not in ROLES_RESPONSABLE_ACADEMIQUE | {UserRole.ADMINISTRATEUR}:
        raise forbidden("FORBIDDEN_ROLE", "Role non autorise.")
    return q.order_by(DemandeEquivalence.date_creation.desc()).all()


def analyze(db: Session, demande_id: UUID, user: User) -> DemandeEquivalence:
    demande = get_for_user(db, demande_id, user)
    if user.role == UserRole.CANDIDAT and demande.candidat_id != user.id:
        raise forbidden("FORBIDDEN_EQUIVALENCE_ACCESS", "Acces refuse.")
    if demande.statut in {EquivalenceStatut.ACCEPTEE, EquivalenceStatut.REJETEE}:
        raise bad_request("EQUIVALENCE_BAD_STATUS", "Une demande deja decidee ne peut plus etre analysee.")
    parcours = db.query(Parcours).filter(Parcours.id == demande.parcours_cible_id).first()
    if parcours is None:
        raise not_found("PARCOURS_NOT_FOUND", "Parcours cible introuvable.")
    if not demande.matieres:
        raise bad_request("EQUIVALENCE_NO_SUBJECTS", "Ajoutez au moins une matiere a analyser.")

    targets = _target_subjects(parcours)
    # reset previous analysis
    for c in list(demande.correspondances):
        db.delete(c)
    db.flush()

    scores: list[float] = []
    couvertes: set[str] = set()
    for mat in demande.matieres:
        best_target = targets[0]
        best_score = 0.0
        for target in targets:
            s = _similarity(mat.nom_matiere, target)
            if s > best_score:
                best_score, best_target = s, target
        if best_score >= 0.6:
            statut = CorrespondanceStatut.ACCEPTEE
            comment = "Correspondance forte avec le referentiel cible."
        elif best_score >= 0.3:
            statut = CorrespondanceStatut.PARTIELLE
            comment = "Correspondance partielle, a valider par un responsable."
        else:
            statut = CorrespondanceStatut.REFUSEE
            comment = "Aucune correspondance suffisante detectee."
        # penalite legere si note faible
        adjusted = best_score
        if mat.note is not None and mat.note < 10:
            adjusted *= 0.7
        scores.append(adjusted)
        if statut == CorrespondanceStatut.ACCEPTEE:
            couvertes.add(best_target)
        db.add(CorrespondanceEquivalence(
            demande_id=demande.id,
            matiere_source=mat.nom_matiere,
            matiere_cible=best_target,
            statut=statut,
            score=round(adjusted * 100, 1),
            commentaire=comment,
        ))

    global_score = round((sum(scores) / len(scores)) * 100, 1) if scores else 0.0
    accepted = sum(1 for s in scores if s >= 0.6)
    partial = sum(1 for s in scores if 0.3 <= s < 0.6)
    rejected = len(scores) - accepted - partial
    manquantes = [t for t in targets if t not in couvertes]
    demande.score_global = global_score
    demande.date_analyse = datetime.now(timezone.utc)
    demande.statut = EquivalenceStatut.PRE_ANALYSEE
    demande.rapport = (
        f"Pre-analyse automatique (indicative, non decisionnelle). "
        f"Score global: {global_score}/100. "
        f"Correspondances: {accepted} acceptee(s), {partial} partielle(s), {rejected} refusee(s) "
        f"sur {len(scores)} matiere(s) comparee(s) au referentiel '{parcours.nom}'. "
        f"Matieres manquantes ou a verifier: {', '.join(manquantes) or 'aucune'}. "
        f"Une validation humaine par un responsable academique est requise."
    )
    db.commit()
    db.refresh(demande)
    return demande


def decide(db: Session, demande_id: UUID, user: User, accepter: bool, commentaire: str | None) -> DemandeEquivalence:
    if user.role not in ROLES_RESPONSABLE_ACADEMIQUE | {UserRole.ADMINISTRATEUR}:
        raise forbidden("FORBIDDEN_ROLE", "Seul un responsable academique peut prendre la decision finale.")
    demande = _get_demande(db, demande_id)
    if demande.statut not in {EquivalenceStatut.PRE_ANALYSEE, EquivalenceStatut.EN_ATTENTE_DECISION}:
        raise bad_request("EQUIVALENCE_BAD_STATUS", "Cette demande ne peut pas etre decidee dans son etat actuel.")
    demande.statut = EquivalenceStatut.ACCEPTEE if accepter else EquivalenceStatut.REJETEE
    demande.commentaire_decision = commentaire
    db.commit()
    db.refresh(demande)
    return demande
