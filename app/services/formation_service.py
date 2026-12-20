"""Service - Gestion des formations (CRUD, recherche, filtres)."""

from uuid import UUID

from sqlalchemy import func, or_

from app.core.errors import bad_request, conflict, not_found
from app.db.session import Session
from app.models.candidature import Candidature
from app.models.parcours import Parcours, ParcoursEtablissement
from app.schemas.formation import FormationCreate, FormationListResponse, FormationRead, FormationUpdate
from app.schemas.parcours import ParcoursEtablissementEnum


def _get_formation_or_404(db: Session, formation_id: UUID) -> Parcours:
    formation = db.query(Parcours).filter(Parcours.id == formation_id).first()
    if formation is None:
        raise not_found("FORMATION_NOT_FOUND", "Formation introuvable.")
    return formation


def _validate_etablissement(value: str | ParcoursEtablissementEnum | ParcoursEtablissement) -> ParcoursEtablissement:
    try:
        return ParcoursEtablissement(value.value if hasattr(value, "value") else value)
    except ValueError:
        raise bad_request("FORMATION_ETABLISSEMENT_INVALID", "Etablissement invalide (IIT ou ISB).")


def list_formations(
    db: Session,
    *,
    q: str | None = None,
    etablissement: str | None = None,
    page: int = 1,
    limit: int = 20,
) -> FormationListResponse:
    query = db.query(Parcours)
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(or_(Parcours.nom.ilike(pattern), Parcours.description.ilike(pattern)))
    if etablissement:
        etab = _validate_etablissement(etablissement)
        query = query.filter(Parcours.etablissement == etab)

    total = query.order_by(None).with_entities(func.count(Parcours.id)).scalar() or 0
    items = (
        query.order_by(Parcours.nom.asc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return FormationListResponse(
        items=[FormationRead.model_validate(item) for item in items],
        total=total,
        page=page,
        limit=limit,
    )


def get_formation(db: Session, formation_id: UUID) -> FormationRead:
    return FormationRead.model_validate(_get_formation_or_404(db, formation_id))


def create_formation(db: Session, data: FormationCreate) -> FormationRead:
    nom = data.nom.strip()
    existing = db.query(Parcours).filter(func.lower(Parcours.nom) == nom.lower()).first()
    if existing is not None:
        raise conflict("FORMATION_ALREADY_EXISTS", "Une formation avec ce nom existe deja.")
    formation = Parcours(
        nom=nom,
        description=data.description.strip() if data.description else None,
        etablissement=_validate_etablissement(data.etablissement),
    )
    db.add(formation)
    db.commit()
    db.refresh(formation)
    return FormationRead.model_validate(formation)


def update_formation(db: Session, formation_id: UUID, data: FormationUpdate) -> FormationRead:
    formation = _get_formation_or_404(db, formation_id)
    updates = data.model_dump(exclude_unset=True)

    if "nom" in updates and updates["nom"] is not None:
        nom = updates["nom"].strip()
        existing = (
            db.query(Parcours)
            .filter(func.lower(Parcours.nom) == nom.lower(), Parcours.id != formation_id)
            .first()
        )
        if existing is not None:
            raise conflict("FORMATION_ALREADY_EXISTS", "Une formation avec ce nom existe deja.")
        formation.nom = nom
    if "description" in updates:
        formation.description = updates["description"].strip() if updates["description"] else None
    if "etablissement" in updates and updates["etablissement"] is not None:
        formation.etablissement = _validate_etablissement(updates["etablissement"])

    db.commit()
    db.refresh(formation)
    return FormationRead.model_validate(formation)


def delete_formation(db: Session, formation_id: UUID) -> None:
    formation = _get_formation_or_404(db, formation_id)
    candidature_count = db.query(func.count(Candidature.id)).filter(Candidature.parcours_id == formation_id).scalar() or 0
    if candidature_count > 0:
        raise conflict(
            "FORMATION_DELETE_CONFLICT",
            "Impossible de supprimer une formation liee a des candidatures existantes.",
        )
    db.delete(formation)
    db.commit()
