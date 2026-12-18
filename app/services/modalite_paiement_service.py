"""Service - Gestion des modalites de paiement (CRUD, recherche, filtres, publication)."""

from uuid import UUID

from sqlalchemy import func, or_

from app.core.errors import bad_request, not_found
from app.db.session import Session
from app.models.frais_scolarite import FraisScolarite
from app.models.modalite_paiement import ModalitePaiement, ModalitePaiementEcheance
from app.models.parcours import Parcours
from app.models.publication import PublicationStatut
from app.schemas.modalite_paiement import (
    EcheancePaiementInput,
    ModalitePaiementCreate,
    ModalitePaiementListResponse,
    ModalitePaiementRead,
    ModalitePaiementUpdate,
)
from app.services.publication_service import apply_official_visibility_filter, normalize_publication_fields, utc_now


def _get_or_404(db: Session, modalite_id: UUID) -> ModalitePaiement:
    obj = db.query(ModalitePaiement).filter(ModalitePaiement.id == modalite_id).first()
    if obj is None:
        raise not_found("MODALITE_PAIEMENT_NOT_FOUND", "Modalite de paiement introuvable.")
    return obj


def _ensure_formation_exists(db: Session, formation_id: UUID) -> None:
    if db.query(Parcours.id).filter(Parcours.id == formation_id).first() is None:
        raise not_found("FORMATION_NOT_FOUND", "Formation introuvable.")


def _get_frais_if_any(db: Session, frais_scolarite_id: UUID | None) -> FraisScolarite | None:
    if frais_scolarite_id is None:
        return None
    frais = db.query(FraisScolarite).filter(FraisScolarite.id == frais_scolarite_id).first()
    if frais is None:
        raise not_found("FRAIS_SCOLARITE_NOT_FOUND", "Frais de scolarite introuvables.")
    return frais


def _validate_echeances(
    *,
    nombre_tranches: int,
    echeances: list[EcheancePaiementInput],
    frais: FraisScolarite | None,
) -> None:
    if nombre_tranches < 1:
        raise bad_request("MODALITE_PAIEMENT_INVALID", "Le nombre de tranches doit etre au moins 1.")
    if not echeances:
        return
    if len(echeances) != nombre_tranches:
        raise bad_request(
            "MODALITE_PAIEMENT_ECHEANCES_MISMATCH",
            "Le nombre d'echeances doit correspondre au nombre de tranches.",
        )
    numeros = [e.numero for e in echeances]
    if len(set(numeros)) != len(numeros):
        raise bad_request("MODALITE_PAIEMENT_DUPLICATE_ECHEANCE", "Les numeros d'echeance doivent etre uniques.")
    expected = set(range(1, nombre_tranches + 1))
    if set(numeros) != expected:
        raise bad_request(
            "MODALITE_PAIEMENT_ECHEANCE_NUMBERS_INVALID",
            "Les numeros d'echeance doivent couvrir la sequence 1..n sans trou.",
        )

    has_all_amounts = all(e.montant is not None for e in echeances)
    has_all_percents = all(e.pourcentage is not None for e in echeances)

    if has_all_percents:
        total_pct = sum(float(e.pourcentage) for e in echeances)  # type: ignore[arg-type]
        if abs(total_pct - 100.0) > 0.01:
            raise bad_request(
                "MODALITE_PAIEMENT_PERCENTAGE_INVALID",
                "La somme des pourcentages des tranches doit etre egale a 100%.",
            )

    if has_all_amounts:
        total_amount = sum(float(e.montant) for e in echeances)  # type: ignore[arg-type]
        if total_amount <= 0:
            raise bad_request("MODALITE_PAIEMENT_AMOUNT_INVALID", "Le montant total des tranches doit etre positif.")
        if frais is not None and abs(total_amount - float(frais.montant)) > 0.01:
            raise bad_request(
                "MODALITE_PAIEMENT_AMOUNT_MISMATCH",
                "La somme des montants des tranches doit correspondre au montant des frais de scolarite.",
            )

    # if both provided, check consistency per line (tolerance for rounding)
    if has_all_amounts and has_all_percents and frais is not None:
        for e in echeances:
            expected_amount = float(frais.montant) * float(e.pourcentage) / 100.0  # type: ignore[arg-type]
            if abs(float(e.montant) - expected_amount) > 1.0:  # type: ignore[arg-type]
                raise bad_request(
                    "MODALITE_PAIEMENT_ECHEANCE_INCONSISTENT",
                    "Montant et pourcentage incoherents pour au moins une tranche.",
                )


def _validate_modalite_consistency(
    db: Session,
    *,
    formation_id: UUID,
    frais_scolarite_id: UUID | None,
    nombre_tranches: int,
    echeances: list[EcheancePaiementInput],
) -> FraisScolarite | None:
    _ensure_formation_exists(db, formation_id)
    frais = _get_frais_if_any(db, frais_scolarite_id)
    if frais is not None and frais.formation_id != formation_id:
        raise bad_request(
            "MODALITE_PAIEMENT_FRAIS_MISMATCH",
            "Les frais de scolarite selectionnes ne correspondent pas a la formation.",
        )
    _validate_echeances(nombre_tranches=nombre_tranches, echeances=echeances, frais=frais)
    return frais


def _replace_echeances(db: Session, modalite: ModalitePaiement, echeances: list[EcheancePaiementInput]) -> None:
    for existing in list(modalite.echeances):
        db.delete(existing)
    db.flush()
    for e in echeances:
        db.add(
            ModalitePaiementEcheance(
                modalite_id=modalite.id,
                numero=e.numero,
                montant=e.montant,
                pourcentage=e.pourcentage,
                date_limite=e.date_limite,
                description=e.description.strip() if e.description else None,
            )
        )


def list_modalites_paiement(
    db: Session,
    *,
    q: str | None = None,
    formation_id: UUID | None = None,
    frais_scolarite_id: UUID | None = None,
    type_paiement: str | None = None,
    statut: PublicationStatut | None = None,
    official_only: bool = True,
    page: int = 1,
    limit: int = 20,
) -> ModalitePaiementListResponse:
    query = db.query(ModalitePaiement)
    if q:
        pattern = f"%{q.strip()}%"
        query = query.filter(
            or_(
                ModalitePaiement.type_paiement.ilike(pattern),
                ModalitePaiement.description.ilike(pattern),
            )
        )
    if formation_id:
        query = query.filter(ModalitePaiement.formation_id == formation_id)
    if frais_scolarite_id:
        query = query.filter(ModalitePaiement.frais_scolarite_id == frais_scolarite_id)
    if type_paiement:
        query = query.filter(ModalitePaiement.type_paiement.ilike(f"%{type_paiement.strip()}%"))

    if official_only:
        query = apply_official_visibility_filter(query, ModalitePaiement)
    elif statut is not None:
        query = query.filter(ModalitePaiement.statut == statut)

    total = query.order_by(None).with_entities(func.count(ModalitePaiement.id)).scalar() or 0
    items = query.order_by(ModalitePaiement.type_paiement.asc()).offset((page - 1) * limit).limit(limit).all()
    return ModalitePaiementListResponse(
        items=[ModalitePaiementRead.model_validate(i) for i in items], total=total, page=page, limit=limit
    )


def get_modalite_paiement(db: Session, modalite_id: UUID, *, official_only: bool = True) -> ModalitePaiementRead:
    obj = _get_or_404(db, modalite_id)
    if official_only:
        visible = apply_official_visibility_filter(db.query(ModalitePaiement), ModalitePaiement).filter(
            ModalitePaiement.id == modalite_id
        ).first()
        if visible is None:
            raise not_found("MODALITE_PAIEMENT_NOT_FOUND", "Modalite de paiement introuvable.")
        obj = visible
    return ModalitePaiementRead.model_validate(obj)


def create_modalite_paiement(
    db: Session, data: ModalitePaiementCreate, *, publisher_id: UUID | None = None
) -> ModalitePaiementRead:
    _validate_modalite_consistency(
        db,
        formation_id=data.formation_id,
        frais_scolarite_id=data.frais_scolarite_id,
        nombre_tranches=data.nombre_tranches,
        echeances=data.echeances,
    )
    pub = normalize_publication_fields(
        statut=data.statut, valid_from=data.valid_from, valid_until=data.valid_until, published_at=None
    )
    obj = ModalitePaiement(
        formation_id=data.formation_id,
        frais_scolarite_id=data.frais_scolarite_id,
        type_paiement=data.type_paiement.strip(),
        nombre_tranches=data.nombre_tranches,
        description=data.description.strip() if data.description else None,
        statut=pub["statut"],
        valid_from=pub["valid_from"],
        valid_until=pub["valid_until"],
        published_at=pub["published_at"],
        published_by_id=publisher_id if pub["statut"] == PublicationStatut.PUBLISHED else None,
    )
    db.add(obj)
    db.flush()
    _replace_echeances(db, obj, data.echeances)
    db.commit()
    db.refresh(obj)
    return ModalitePaiementRead.model_validate(obj)


def update_modalite_paiement(
    db: Session, modalite_id: UUID, data: ModalitePaiementUpdate, *, publisher_id: UUID | None = None
) -> ModalitePaiementRead:
    obj = _get_or_404(db, modalite_id)
    updates = data.model_dump(exclude_unset=True)

    target_formation_id = updates.get("formation_id", obj.formation_id) or obj.formation_id
    target_frais_id = updates.get("frais_scolarite_id", obj.frais_scolarite_id)
    target_nombre_tranches = updates.get("nombre_tranches", obj.nombre_tranches) or obj.nombre_tranches
    target_echeances = updates.get("echeances", None)
    echeances_for_validation = (
        [EcheancePaiementInput.model_validate(e) for e in target_echeances]
        if target_echeances is not None
        else [EcheancePaiementInput(numero=e.numero, montant=e.montant, pourcentage=e.pourcentage, date_limite=e.date_limite, description=e.description) for e in obj.echeances]
    )

    _validate_modalite_consistency(
        db,
        formation_id=target_formation_id,
        frais_scolarite_id=target_frais_id,
        nombre_tranches=target_nombre_tranches,
        echeances=echeances_for_validation,
    )

    if "formation_id" in updates and updates["formation_id"] is not None:
        obj.formation_id = updates["formation_id"]
    if "frais_scolarite_id" in updates:
        obj.frais_scolarite_id = updates["frais_scolarite_id"]
    if "type_paiement" in updates and updates["type_paiement"] is not None:
        obj.type_paiement = updates["type_paiement"].strip()
    if "nombre_tranches" in updates and updates["nombre_tranches"] is not None:
        obj.nombre_tranches = updates["nombre_tranches"]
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

    if target_echeances is not None:
        _replace_echeances(db, obj, [EcheancePaiementInput.model_validate(e) for e in target_echeances])

    db.commit()
    db.refresh(obj)
    return ModalitePaiementRead.model_validate(obj)


def set_modalite_paiement_status(
    db: Session, modalite_id: UUID, statut: PublicationStatut, *, publisher_id: UUID | None = None
) -> ModalitePaiementRead:
    obj = _get_or_404(db, modalite_id)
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
    return ModalitePaiementRead.model_validate(obj)


def delete_modalite_paiement(db: Session, modalite_id: UUID) -> None:
    obj = _get_or_404(db, modalite_id)
    db.delete(obj)
    db.commit()
