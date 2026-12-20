"""Service - Gestion des conditions d'admission (CRUD, recherche, filtres, publication)."""

from uuid import UUID

from sqlalchemy import func, or_

from app.core.errors import not_found
from app.db.session import Session
from app.models.condition_admission import ConditionAdmission
from app.models.parcours import Parcours
from app.models.publication import PublicationStatut
from app.schemas.condition_admission import (
    ConditionAdmissionCreate,
    ConditionAdmissionListResponse,
    ConditionAdmissionRead,
    ConditionAdmissionUpdate,
)
from app.services.publication_service import apply_official_visibility_filter, normalize_publication_fields, utc_now


def _get_or_404(db: Session, condition_id: UUID) -> ConditionAdmission:
    obj = db.query(ConditionAdmission).filter(ConditionAdmission.id == condition_id).first()
    if obj is None:
        raise not_found("CONDITION_ADMISSION_NOT_FOUND", "Condition d'admission introuvable.")
    return obj


def _ensure_formation_exists(db: Session, formation_id: UUID) -> None:
    if db.query(Parcours.id).filter(Parcours.id == formation_id).first() is None:
        raise not_found("FORMATION_NOT_FOUND", "Formation introuvable.")


def list_conditions(
    db: Session,
    *,
    q: str | None = None,
    formation_id: UUID | None = None,
    type_condition: str | None = None,
    statut: PublicationStatut | None = None,
    official_only: bool = True,
    page: int = 1,
    limit: int = 20,
) -> ConditionAdmissionListResponse:
    query = db.query(ConditionAdmission)
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(
            or_(
                ConditionAdmission.titre.ilike(pattern),
                ConditionAdmission.description.ilike(pattern),
                ConditionAdmission.type_condition.ilike(pattern),
                ConditionAdmission.niveau_requis.ilike(pattern),
                ConditionAdmission.documents_demandes.ilike(pattern),
            )
        )
    if formation_id:
        query = query.filter(ConditionAdmission.formation_id == formation_id)
    if type_condition:
        query = query.filter(ConditionAdmission.type_condition.ilike(f"%{type_condition.strip()}%"))

    if official_only:
        query = apply_official_visibility_filter(query, ConditionAdmission)
    elif statut is not None:
        query = query.filter(ConditionAdmission.statut == statut)

    total = query.order_by(None).with_entities(func.count(ConditionAdmission.id)).scalar() or 0
    items = query.order_by(ConditionAdmission.titre.asc()).offset((page - 1) * limit).limit(limit).all()
    return ConditionAdmissionListResponse(
        items=[ConditionAdmissionRead.model_validate(i) for i in items], total=total, page=page, limit=limit
    )


def get_condition(db: Session, condition_id: UUID, *, official_only: bool = True) -> ConditionAdmissionRead:
    obj = _get_or_404(db, condition_id)
    if official_only:
        # hide non-official as not found to avoid leaking drafts
        visible = apply_official_visibility_filter(db.query(ConditionAdmission), ConditionAdmission).filter(
            ConditionAdmission.id == condition_id
        ).first()
        if visible is None:
            raise not_found("CONDITION_ADMISSION_NOT_FOUND", "Condition d'admission introuvable.")
        obj = visible
    return ConditionAdmissionRead.model_validate(obj)


def create_condition(db: Session, data: ConditionAdmissionCreate, *, publisher_id: UUID | None = None) -> ConditionAdmissionRead:
    _ensure_formation_exists(db, data.formation_id)
    pub = normalize_publication_fields(
        statut=data.statut,
        valid_from=data.valid_from,
        valid_until=data.valid_until,
        published_at=None,
    )
    obj = ConditionAdmission(
        titre=data.titre.strip(),
        description=data.description.strip() if data.description else None,
        type_condition=data.type_condition.strip() if data.type_condition else None,
        niveau_requis=data.niveau_requis.strip() if data.niveau_requis else None,
        documents_demandes=data.documents_demandes.strip() if data.documents_demandes else None,
        formation_id=data.formation_id,
        statut=pub["statut"],
        valid_from=pub["valid_from"],
        valid_until=pub["valid_until"],
        published_at=pub["published_at"],
        published_by_id=publisher_id if pub["statut"] == PublicationStatut.PUBLISHED else None,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return ConditionAdmissionRead.model_validate(obj)


def update_condition(db: Session, condition_id: UUID, data: ConditionAdmissionUpdate, *, publisher_id: UUID | None = None) -> ConditionAdmissionRead:
    obj = _get_or_404(db, condition_id)
    updates = data.model_dump(exclude_unset=True)

    if "formation_id" in updates and updates["formation_id"] is not None:
        _ensure_formation_exists(db, updates["formation_id"])
        obj.formation_id = updates["formation_id"]
    if "titre" in updates and updates["titre"] is not None:
        obj.titre = updates["titre"].strip()
    if "description" in updates:
        obj.description = updates["description"].strip() if updates["description"] else None
    if "type_condition" in updates:
        obj.type_condition = updates["type_condition"].strip() if updates["type_condition"] else None
    if "niveau_requis" in updates:
        obj.niveau_requis = updates["niveau_requis"].strip() if updates["niveau_requis"] else None
    if "documents_demandes" in updates:
        obj.documents_demandes = updates["documents_demandes"].strip() if updates["documents_demandes"] else None

    new_statut = updates.get("statut", obj.statut)
    new_valid_from = updates.get("valid_from", obj.valid_from)
    new_valid_until = updates.get("valid_until", obj.valid_until)
    pub = normalize_publication_fields(
        statut=new_statut,
        valid_from=new_valid_from,
        valid_until=new_valid_until,
        published_at=obj.published_at,
        existing_published_at=obj.published_at,
    )
    obj.statut = pub["statut"]
    obj.valid_from = pub["valid_from"]
    obj.valid_until = pub["valid_until"]
    obj.published_at = pub["published_at"]
    if obj.statut == PublicationStatut.PUBLISHED and obj.published_by_id is None:
        obj.published_by_id = publisher_id

    db.commit()
    db.refresh(obj)
    return ConditionAdmissionRead.model_validate(obj)


def set_condition_status(
    db: Session, condition_id: UUID, statut: PublicationStatut, *, publisher_id: UUID | None = None
) -> ConditionAdmissionRead:
    obj = _get_or_404(db, condition_id)
    pub = normalize_publication_fields(
        statut=statut,
        valid_from=obj.valid_from,
        valid_until=obj.valid_until,
        published_at=obj.published_at,
        existing_published_at=obj.published_at,
    )
    obj.statut = pub["statut"]
    obj.valid_from = pub["valid_from"]
    obj.valid_until = pub["valid_until"]
    obj.published_at = pub["published_at"]
    if statut == PublicationStatut.PUBLISHED:
        obj.published_at = obj.published_at or utc_now()
        obj.published_by_id = publisher_id or obj.published_by_id
    elif statut == PublicationStatut.DRAFT:
        # depublier: not visible; keep published_at history null? better clear to avoid confusion
        obj.published_at = None
    # ARCHIVED keeps published_at as trace
    db.commit()
    db.refresh(obj)
    return ConditionAdmissionRead.model_validate(obj)


def delete_condition(db: Session, condition_id: UUID) -> None:
    obj = _get_or_404(db, condition_id)
    db.delete(obj)
    db.commit()
