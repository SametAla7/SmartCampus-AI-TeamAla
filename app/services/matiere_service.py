"""Service - Gestion des matieres (CRUD, recherche, filtres)."""

from uuid import UUID

from sqlalchemy import func, or_

from app.core.errors import not_found
from app.db.session import Session
from app.models.matiere import Matiere
from app.models.programme_pedagogique import ProgrammePedagogique
from app.schemas.matiere import MatiereCreate, MatiereListResponse, MatiereRead, MatiereUpdate


def _get_or_404(db: Session, matiere_id: UUID) -> Matiere:
    obj = db.query(Matiere).filter(Matiere.id == matiere_id).first()
    if obj is None:
        raise not_found("MATIERE_NOT_FOUND", "Matiere introuvable.")
    return obj


def _ensure_programme_exists(db: Session, programme_id: UUID) -> None:
    if db.query(ProgrammePedagogique.id).filter(ProgrammePedagogique.id == programme_id).first() is None:
        raise not_found("PROGRAMME_NOT_FOUND", "Programme pedagogique introuvable.")


def list_matieres(
    db: Session,
    *,
    q: str | None = None,
    programme_id: UUID | None = None,
    semestre: int | None = None,
    page: int = 1,
    limit: int = 20,
) -> MatiereListResponse:
    query = db.query(Matiere)
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(
            or_(Matiere.nom.ilike(pattern), Matiere.code.ilike(pattern), Matiere.description.ilike(pattern))
        )
    if programme_id:
        query = query.filter(Matiere.programme_id == programme_id)
    if semestre is not None:
        query = query.filter(Matiere.semestre == semestre)

    total = query.order_by(None).with_entities(func.count(Matiere.id)).scalar() or 0
    items = query.order_by(Matiere.nom.asc()).offset((page - 1) * limit).limit(limit).all()
    return MatiereListResponse(
        items=[MatiereRead.model_validate(i) for i in items], total=total, page=page, limit=limit
    )


def get_matiere(db: Session, matiere_id: UUID) -> MatiereRead:
    return MatiereRead.model_validate(_get_or_404(db, matiere_id))


def create_matiere(db: Session, data: MatiereCreate) -> MatiereRead:
    _ensure_programme_exists(db, data.programme_id)
    obj = Matiere(
        nom=data.nom.strip(),
        code=data.code.strip() if data.code else None,
        description=data.description.strip() if data.description else None,
        credits=data.credits,
        semestre=data.semestre,
        programme_id=data.programme_id,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return MatiereRead.model_validate(obj)


def update_matiere(db: Session, matiere_id: UUID, data: MatiereUpdate) -> MatiereRead:
    obj = _get_or_404(db, matiere_id)
    updates = data.model_dump(exclude_unset=True)

    if "programme_id" in updates and updates["programme_id"] is not None:
        _ensure_programme_exists(db, updates["programme_id"])
        obj.programme_id = updates["programme_id"]
    if "nom" in updates and updates["nom"] is not None:
        obj.nom = updates["nom"].strip()
    if "code" in updates:
        obj.code = updates["code"].strip() if updates["code"] else None
    if "description" in updates:
        obj.description = updates["description"].strip() if updates["description"] else None
    if "credits" in updates:
        obj.credits = updates["credits"]
    if "semestre" in updates:
        obj.semestre = updates["semestre"]

    db.commit()
    db.refresh(obj)
    return MatiereRead.model_validate(obj)


def delete_matiere(db: Session, matiere_id: UUID) -> None:
    obj = _get_or_404(db, matiere_id)
    db.delete(obj)
    db.commit()
