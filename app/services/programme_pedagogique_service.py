"""Service - Gestion des programmes pedagogiques (CRUD, recherche, filtres)."""

from uuid import UUID

from sqlalchemy import func, or_

from app.core.errors import bad_request, not_found
from app.db.session import Session
from app.models.parcours import Parcours
from app.models.programme_pedagogique import ProgrammePedagogique
from app.models.specialite import Specialite
from app.schemas.programme_pedagogique import (
    ProgrammePedagogiqueCreate,
    ProgrammePedagogiqueListResponse,
    ProgrammePedagogiqueRead,
    ProgrammePedagogiqueUpdate,
)


def _get_or_404(db: Session, programme_id: UUID) -> ProgrammePedagogique:
    obj = db.query(ProgrammePedagogique).filter(ProgrammePedagogique.id == programme_id).first()
    if obj is None:
        raise not_found("PROGRAMME_NOT_FOUND", "Programme pedagogique introuvable.")
    return obj


def _ensure_formation_exists(db: Session, formation_id: UUID) -> None:
    if db.query(Parcours.id).filter(Parcours.id == formation_id).first() is None:
        raise not_found("FORMATION_NOT_FOUND", "Formation introuvable.")


def _validate_specialite(db: Session, specialite_id: UUID | None, formation_id: UUID) -> None:
    if specialite_id is None:
        return
    specialite = db.query(Specialite).filter(Specialite.id == specialite_id).first()
    if specialite is None:
        raise not_found("SPECIALITE_NOT_FOUND", "Specialite introuvable.")
    if specialite.formation_id != formation_id:
        raise bad_request(
            "PROGRAMME_SPECIALITE_MISMATCH",
            "La specialite ne correspond pas a la formation selectionnee.",
        )


def list_programmes(
    db: Session,
    *,
    q: str | None = None,
    formation_id: UUID | None = None,
    specialite_id: UUID | None = None,
    niveau: str | None = None,
    page: int = 1,
    limit: int = 20,
) -> ProgrammePedagogiqueListResponse:
    query = db.query(ProgrammePedagogique)
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(
            or_(
                ProgrammePedagogique.titre.ilike(pattern),
                ProgrammePedagogique.description.ilike(pattern),
                ProgrammePedagogique.niveau.ilike(pattern),
            )
        )
    if formation_id:
        query = query.filter(ProgrammePedagogique.formation_id == formation_id)
    if specialite_id:
        query = query.filter(ProgrammePedagogique.specialite_id == specialite_id)
    if niveau:
        query = query.filter(ProgrammePedagogique.niveau.ilike(f"%{niveau.strip()}%"))

    total = query.order_by(None).with_entities(func.count(ProgrammePedagogique.id)).scalar() or 0
    items = query.order_by(ProgrammePedagogique.titre.asc()).offset((page - 1) * limit).limit(limit).all()
    return ProgrammePedagogiqueListResponse(
        items=[ProgrammePedagogiqueRead.model_validate(i) for i in items], total=total, page=page, limit=limit
    )


def get_programme(db: Session, programme_id: UUID) -> ProgrammePedagogiqueRead:
    return ProgrammePedagogiqueRead.model_validate(_get_or_404(db, programme_id))


def create_programme(db: Session, data: ProgrammePedagogiqueCreate) -> ProgrammePedagogiqueRead:
    _ensure_formation_exists(db, data.formation_id)
    _validate_specialite(db, data.specialite_id, data.formation_id)
    obj = ProgrammePedagogique(
        titre=data.titre.strip(),
        description=data.description.strip() if data.description else None,
        niveau=data.niveau.strip() if data.niveau else None,
        formation_id=data.formation_id,
        specialite_id=data.specialite_id,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return ProgrammePedagogiqueRead.model_validate(obj)


def update_programme(db: Session, programme_id: UUID, data: ProgrammePedagogiqueUpdate) -> ProgrammePedagogiqueRead:
    obj = _get_or_404(db, programme_id)
    updates = data.model_dump(exclude_unset=True)

    target_formation_id = updates.get("formation_id", obj.formation_id) or obj.formation_id
    target_specialite_id = updates.get("specialite_id", obj.specialite_id)

    if "formation_id" in updates and updates["formation_id"] is not None:
        _ensure_formation_exists(db, updates["formation_id"])
        obj.formation_id = updates["formation_id"]
    if "specialite_id" in updates:
        _validate_specialite(db, updates["specialite_id"], target_formation_id)
        obj.specialite_id = updates["specialite_id"]
    elif obj.specialite_id is not None:
        # ensure existing specialite is still consistent if formation changed
        _validate_specialite(db, obj.specialite_id, target_formation_id)

    if "titre" in updates and updates["titre"] is not None:
        obj.titre = updates["titre"].strip()
    if "description" in updates:
        obj.description = updates["description"].strip() if updates["description"] else None
    if "niveau" in updates:
        obj.niveau = updates["niveau"].strip() if updates["niveau"] else None

    db.commit()
    db.refresh(obj)
    return ProgrammePedagogiqueRead.model_validate(obj)


def delete_programme(db: Session, programme_id: UUID) -> None:
    obj = _get_or_404(db, programme_id)
    db.delete(obj)
    db.commit()
