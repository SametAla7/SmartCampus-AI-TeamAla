"""Service - Entretiens et demandes de complement."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.errors import bad_request, conflict, forbidden, not_found
from app.db.session import Session as DBSession
from app.models.candidature import Candidature
from app.models.demande_complement import DemandeComplement, DemandeComplementStatut
from app.models.entretien import Entretien
from app.models.user import User, UserRole
from app.schemas.entretien import DemandeComplementCreate, DemandeComplementRead, EntretienApproval, EntretienCreate, EntretienRead
from app.services.candidature_service import can_access_candidature


def create_entretien(db: Session, candidature_id: UUID, user: User, data: EntretienCreate) -> Entretien:
    if user.role != UserRole.RESPONSABLE and user.role != UserRole.ADMINISTRATEUR:
        raise forbidden("FORBIDDEN_ROLE", "Seul un responsable peut organiser un entretien.")
    candidature = db.query(Candidature).filter(Candidature.id == candidature_id).first()
    if candidature is None:
        raise not_found("CANDIDATURE_NOT_FOUND", "Candidature introuvable.")
    existing = db.query(Entretien).filter(Entretien.candidature_id == candidature_id).first()
    if existing is not None:
        raise conflict("ENTRETIEN_ALREADY_EXISTS", "Une candidature ne peut avoir qu'un seul entretien.")
    entretien = Entretien(
        candidature_id=candidature_id,
        responsable_entretien_id=user.id,
        date=data.date,
        approuve=False,
    )
    db.add(entretien)
    db.commit()
    db.refresh(entretien)
    return entretien


def get_entretien(db: Session, entretien_id: UUID) -> Entretien:
    entretien = db.query(Entretien).filter(Entretien.id == entretien_id).first()
    if entretien is None:
        raise not_found("ENTRETIEN_NOT_FOUND", "Entretien introuvable.")
    return entretien


def list_entretiens(db: Session, user: User) -> list[Entretien]:
    if user.role == UserRole.CANDIDAT:
        return db.query(Entretien).join(Candidature, Candidature.id == Entretien.candidature_id).filter(Candidature.candidat_id == user.id).all()
    if user.role == UserRole.RESPONSABLE:
        return db.query(Entretien).join(Candidature, Candidature.id == Entretien.candidature_id).filter(
            or_(Candidature.responsable_id == user.id, Entretien.responsable_entretien_id == user.id)
        ).all()
    raise forbidden("FORBIDDEN_LIST", "Cette liste n'est pas accessible pour votre role.")


def approve_entretien(db: Session, entretien_id: UUID, user: User, data: EntretienApproval) -> Entretien:
    entretien = get_entretien(db, entretien_id)
    if user.role != UserRole.RESPONSABLE and user.role != UserRole.ADMINISTRATEUR:
        raise forbidden("FORBIDDEN_APPROVAL", "Seul un responsable peut enregistrer une approbation.")
    candidature = db.query(Candidature).filter(Candidature.id == entretien.candidature_id).first()
    is_assigned_responsable = candidature is not None and candidature.responsable_id == user.id
    if user.id != entretien.responsable_entretien_id and not is_assigned_responsable and user.role != UserRole.ADMINISTRATEUR:
        raise forbidden("FORBIDDEN_APPROVAL", "Vous n'etes pas le responsable de cet entretien.")
    if entretien.approuve and not data.approuve:
        raise conflict("ENTRETIEN_ALREADY_APPROVED", "Une approbation d'entretien ne peut plus etre modifiee.")
    if data.approuve:
        entretien.approuve = True
        db.commit()
        db.refresh(entretien)
    return entretien


def request_entretien_change(db: Session, entretien_id: UUID, user: User) -> DemandeComplement:
    """Record a candidate request to choose another interview time."""
    entretien = get_entretien(db, entretien_id)
    candidature = db.query(Candidature).filter(Candidature.id == entretien.candidature_id).first()
    if user.role != UserRole.CANDIDAT or candidature is None or candidature.candidat_id != user.id:
        raise forbidden("FORBIDDEN_DATE_REQUEST", "Seul le candidat concerne peut demander un autre creneau.")

    pending_request = db.query(DemandeComplement).filter(
        DemandeComplement.candidature_id == candidature.id,
        DemandeComplement.type_document == "CHANGEMENT_CRENEAU",
        DemandeComplement.statut == DemandeComplementStatut.EN_ATTENTE,
    ).first()
    if pending_request is not None:
        raise conflict("DATE_CHANGE_ALREADY_REQUESTED", "Une demande de changement de creneau est deja en attente.")

    request = DemandeComplement(
        candidature_id=candidature.id,
        contenu="Le candidat demande un autre creneau pour son entretien.",
        type_document="CHANGEMENT_CRENEAU",
        statut=DemandeComplementStatut.EN_ATTENTE,
        demande_par_id=user.id,
    )
    db.add(request)
    db.commit()
    db.refresh(request)
    return request


def reschedule_entretien(db: Session, entretien_id: UUID, user: User, data: EntretienCreate) -> Entretien:
    """Set a new proposed interview time and resolve any pending candidate request."""
    entretien = get_entretien(db, entretien_id)
    candidature = db.query(Candidature).filter(Candidature.id == entretien.candidature_id).first()
    if candidature is None:
        raise not_found("CANDIDATURE_NOT_FOUND", "Candidature introuvable.")
    if user.role != UserRole.ADMINISTRATEUR and (
        user.role != UserRole.RESPONSABLE or not can_access_candidature(db, user, candidature)
    ):
        raise forbidden("FORBIDDEN_RESCHEDULE", "Vous ne pouvez pas modifier cet entretien.")

    entretien.date = data.date
    entretien.approuve = False
    pending_requests = db.query(DemandeComplement).filter(
        DemandeComplement.candidature_id == candidature.id,
        DemandeComplement.type_document == "CHANGEMENT_CRENEAU",
        DemandeComplement.statut == DemandeComplementStatut.EN_ATTENTE,
    ).all()
    for request in pending_requests:
        request.statut = DemandeComplementStatut.TRAITEE

    db.commit()
    db.refresh(entretien)
    return entretien


def create_demande_complement(db: Session, candidature_id: UUID, user: User, data: DemandeComplementCreate) -> DemandeComplement:
    if user.role != UserRole.RESPONSABLE and user.role != UserRole.ADMINISTRATEUR:
        raise forbidden("FORBIDDEN_DEMANDE_COMPLEMENT", "Seul un responsable peut demander un complement.")
    candidature = db.query(Candidature).filter(Candidature.id == candidature_id).first()
    if candidature is None:
        raise not_found("CANDIDATURE_NOT_FOUND", "Candidature introuvable.")
    demande = DemandeComplement(
        candidature_id=candidature_id,
        contenu=data.contenu,
        informations_attendues=data.informations_attendues,
        type_document=data.type_document,
        statut=DemandeComplementStatut.EN_ATTENTE,
        demande_par_id=user.id,
    )
    db.add(demande)
    db.commit()
    db.refresh(demande)
    return demande


def list_demandes_complement(db: Session, candidature_id: UUID, user: User) -> list[DemandeComplementRead]:
    """Liste les demandes de complement d'information / documents d'une candidature."""
    from app.models.candidature import Candidature as CandidatureModel

    candidature = db.query(CandidatureModel).filter(CandidatureModel.id == candidature_id).first()
    if candidature is None:
        raise not_found("CANDIDATURE_NOT_FOUND", "Candidature introuvable.")
    if not can_access_candidature(db, user, candidature):
        raise forbidden("FORBIDDEN_DEMANDE_COMPLEMENT", "Acces refuse a cette demande.")
    demandes = (
        db.query(DemandeComplement)
        .filter(DemandeComplement.candidature_id == candidature_id)
        .order_by(DemandeComplement.date_demande.desc())
        .all()
    )
    return [DemandeComplementRead.model_validate(d) for d in demandes]
