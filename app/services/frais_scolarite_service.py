"""Service - Gestion des frais de scolarite (CRUD, recherche, filtres, publication)."""

from uuid import UUID

from sqlalchemy import func, or_

from app.core.errors import bad_request, not_found
from app.db.session import Session
from app.models.frais_scolarite import FraisScolarite
from app.models.modalite_paiement import ModalitePaiement
from app.models.parcours import Parcours
from app.models.publication import PublicationStatut
from app.schemas.frais_scolarite import (
    FraisScolariteCreate,
    FraisScolariteListResponse,
    FraisScolariteRead,
    FraisScolariteUpdate,
)
from app.services.publication_service import apply_official_visibility_filter, normalize_publication_fields, utc_now


def _get_or_404(db: Session, frais_id: UUID) -> FraisScolarite:
    obj = db.query(FraisScolarite).filter(FraisScolarite.id == frais_id).first()
    if obj is None:
        raise not_found("FRAIS_SCOLARITE_NOT_FOUND", "Frais de scolarite introuvables.")
    return obj


def _ensure_formation_exists(db: Session, formation_id: UUID) -> None:
    if db.query(Parcours.id).filter(Parcours.id == formation_id).first() is None:
        raise not_found("FORMATION_NOT_FOUND", "Formation introuvable.")


def list_frais_scolarite(
    db: Session,
    *,
    q: str | None = None,
    formation_id: UUID | None = None,
    annee_universitaire: str | None = None,
    montant_min: float | None = None,
    montant_max: float | None = None,
    statut: PublicationStatut | None = None,
    official_only: bool = True,
    page: int = 1,
    limit: int = 20,
) -> FraisScolariteListResponse:
    query = db.query(FraisScolarite)
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(
            or_(
                FraisScolarite.description.ilike(pattern),
                FraisScolarite.annee_universitaire.ilike(pattern),
                FraisScolarite.devise.ilike(pattern),
            )
        )
    if formation_id:
        query = query.filter(FraisScolarite.formation_id == formation_id)
    if annee_universitaire:
        query = query.filter(FraisScolarite.annee_universitaire.ilike(f"%{annee_universitaire.strip()}%"))
    if montant_min is not None:
        query = query.filter(FraisScolarite.montant >= montant_min)
    if montant_max is not None:
        query = query.filter(FraisScolarite.montant <= montant_max)

    if official_only:
        query = apply_official_visibility_filter(query, FraisScolarite)
    elif statut is not None:
        query = query.filter(FraisScolarite.statut == statut)

    total = query.order_by(None).with_entities(func.count(FraisScolarite.id)).scalar() or 0
    items = (
        query.order_by(FraisScolarite.annee_universitaire.desc(), FraisScolarite.montant.asc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return FraisScolariteListResponse(
        items=[FraisScolariteRead.model_validate(i) for i in items], total=total, page=page, limit=limit
    )


def get_frais_scolarite(db: Session, frais_id: UUID, *, official_only: bool = True) -> FraisScolariteRead:
    obj = _get_or_404(db, frais_id)
    if official_only:
        visible = apply_official_visibility_filter(db.query(FraisScolarite), FraisScolarite).filter(
            FraisScolarite.id == frais_id
        ).first()
        if visible is None:
            raise not_found("FRAIS_SCOLARITE_NOT_FOUND", "Frais de scolarite introuvables.")
        obj = visible
    return FraisScolariteRead.model_validate(obj)


def create_frais_scolarite(db: Session, data: FraisScolariteCreate, *, publisher_id: UUID | None = None) -> FraisScolariteRead:
    _ensure_formation_exists(db, data.formation_id)
    pub = normalize_publication_fields(
        statut=data.statut, valid_from=data.valid_from, valid_until=data.valid_until, published_at=None
    )
    obj = FraisScolarite(
        formation_id=data.formation_id,
        montant=data.montant,
        devise=data.devise.strip().upper(),
        annee_universitaire=data.annee_universitaire.strip(),
        description=data.description.strip() if data.description else None,
        statut=pub["statut"],
        valid_from=pub["valid_from"],
        valid_until=pub["valid_until"],
        published_at=pub["published_at"],
        published_by_id=publisher_id if pub["statut"] == PublicationStatut.PUBLISHED else None,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    return FraisScolariteRead.model_validate(obj)


def update_frais_scolarite(
    db: Session, frais_id: UUID, data: FraisScolariteUpdate, *, publisher_id: UUID | None = None
) -> FraisScolariteRead:
    obj = _get_or_404(db, frais_id)
    updates = data.model_dump(exclude_unset=True)

    if "formation_id" in updates and updates["formation_id"] is not None:
        new_formation_id = updates["formation_id"]
        if new_formation_id != obj.formation_id:
            linked_modalite = (
                db.query(ModalitePaiement.id)
                .filter(ModalitePaiement.frais_scolarite_id == frais_id)
                .first()
            )
            if linked_modalite is not None:
                raise bad_request(
                    "FRAIS_SCOLARITE_FORMATION_CHANGE_WITH_MODALITES",
                    "Impossible de changer la formation de frais de scolarite deja lies a des modalites de paiement.",
                )
        _ensure_formation_exists(db, new_formation_id)
        obj.formation_id = new_formation_id
    if "montant" in updates and updates["montant"] is not None:
        obj.montant = updates["montant"]
    if "devise" in updates and updates["devise"] is not None:
        obj.devise = updates["devise"].strip().upper()
    if "annee_universitaire" in updates and updates["annee_universitaire"] is not None:
        obj.annee_universitaire = updates["annee_universitaire"].strip()
    if "description" in updates:
        obj.description = updates["description"].strip() if updates["description"] else None

    pub = normalize_publication_fields(
        statut=updates.get("statut", obj.statut),
        valid_from=updates.get("valid_from", obj.valid_from),
        valid_until=updates.get("valid_until", obj.valid_until),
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
    return FraisScolariteRead.model_validate(obj)


def set_frais_scolarite_status(
    db: Session, frais_id: UUID, statut: PublicationStatut, *, publisher_id: UUID | None = None
) -> FraisScolariteRead:
    obj = _get_or_404(db, frais_id)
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
        obj.published_at = None
    db.commit()
    db.refresh(obj)
    return FraisScolariteRead.model_validate(obj)


def delete_frais_scolarite(db: Session, frais_id: UUID) -> None:
    obj = _get_or_404(db, frais_id)
    db.delete(obj)
    db.commit()
