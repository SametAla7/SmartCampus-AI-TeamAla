"""Service - Gestion des specialites (CRUD, recherche, filtres)."""

from uuid import UUID

from sqlalchemy import func, or_

from app.core.errors import conflict, not_found
from app.db.session import Session
from app.models.parcours import Parcours
from app.models.specialite import Specialite
from app.schemas.specialite import SpecialiteCreate, SpecialiteListResponse, SpecialiteRead, SpecialiteUpdate


def _get_or_404(db: Session, specialite_id: UUID) -> Specialite:
    obj = db.query(Specialite).filter(Specialite.id == specialite_id).first()
    if obj is None:
        raise not_found("SPECIALITE_NOT_FOUND", "Specialite introuvable.")
    return obj


def _ensure_formation_exists(db: Session, formation_id: UUID) -> None:
    exists = db.query(Parcours.id).filter(Parcours.id == formation_id).first()
    if exists is None:
        raise not_found("FORMATION_NOT_FOUND", "Formation introuvable.")


def list_specialites(
    db: Session,
    *,
    q: str | None = None,
    formation_id: UUID | None = None,
    page: int = 1,
    limit: int = 20,
) -> SpecialiteListResponse:
    query = db.query(Specialite)
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Specialite.nom.ilike(pattern),
                Specialite.code.ilike(pattern),
                Specialite.description.ilike(pattern),
            )
        )
    if formation_id:
        query = query.filter(Specialite.formation_id == formation_id)

    total = query.order_by(None).with_entities(func.count(Specialite.id)).scalar() or 0
    items = query.order_by(Specialite.nom.asc()).offset((page - 1) * limit).limit(limit).all()
    return SpecialiteListResponse(
        items=[SpecialiteRead.model_validate(i) for i in items], total=total, page=page, limit=limit
    )


def get_specialite(db: Session, specialite_id: UUID) -> SpecialiteRead:
    return SpecialiteRead.model_validate(_get_or_404(db, specialite_id))


def create_specialite(db: Session, data: SpecialiteCreate) -> SpecialiteRead:
    _ensure_formation_exists(db, data.formation_id)
    nom = data.nom.strip()
    existing = (
        db.query(Specialite)
        .filter(Specialite.formation_id == data.formation_id, func.lower(Specialite.nom) == nom.lower())
        .first()
    )
    if existing is not None:
        raise conflict("SPECIALITE_ALREADY_EXISTS", "Cette specialite existe deja pour cette formation.")
    obj = Specialite(
        nom=nom,
        code=data.code.strip() if data.code else None,
        description=data.description.strip() if data.description else None,
        formation_id=data.formation_id,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return SpecialiteRead.model_validate(obj)


def update_specialite(db: Session, specialite_id: UUID, data: SpecialiteUpdate) -> SpecialiteRead:
    obj = _get_or_404(db, specialite_id)
    updates = data.model_dump(exclude_unset=True)

    target_formation_id = updates.get("formation_id", obj.formation_id)
    if "formation_id" in updates and updates["formation_id"] is not None:
        _ensure_formation_exists(db, updates["formation_id"])
        obj.formation_id = updates["formation_id"]

    if "nom" in updates and updates["nom"] is not None:
        nom = updates["nom"].strip()
        existing = (
            db.query(Specialite)
            .filter(
                Specialite.formation_id == target_formation_id,
                func.lower(Specialite.nom) == nom.lower(),
                Specialite.id != specialite_id,
            )
            .first()
        )
        if existing is not None:
            raise conflict("SPECIALITE_ALREADY_EXISTS", "Cette specialite existe deja pour cette formation.")
        obj.nom = nom
    if "code" in updates:
        obj.code = updates["code"].strip() if updates["code"] else None
    if "description" in updates:
        obj.description = updates["description"].strip() if updates["description"] else None

    db.commit()
    db.refresh(obj)
    return SpecialiteRead.model_validate(obj)


def delete_specialite(db: Session, specialite_id: UUID) -> None:
    obj = _get_or_404(db, specialite_id)
    db.delete(obj)
    db.commit()
