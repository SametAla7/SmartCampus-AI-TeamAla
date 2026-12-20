"""Routes - Conditions d'admission."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_optional_user, require_role
from app.db.session import Session, get_db
from app.models.publication import PublicationStatut
from app.models.user import User, UserRole
from app.schemas.condition_admission import (
    ConditionAdmissionCreate,
    ConditionAdmissionListResponse,
    ConditionAdmissionRead,
    ConditionAdmissionUpdate,
)
from app.services.condition_admission_service import (
    create_condition,
    delete_condition,
    get_condition,
    list_conditions,
    set_condition_status,
    update_condition,
)

router = APIRouter(prefix="/conditions-admission", tags=["Conditions d'admission"])


def _is_responsable(user: User | None) -> bool:
    return user is not None and user.role == UserRole.RESPONSABLE


@router.get("", response_model=ConditionAdmissionListResponse, summary="Lister les conditions d'admission")
def list_conditions_endpoint(
    q: str | None = Query(default=None, description="Recherche par titre/description/type/niveau/documents"),
    formation_id: UUID | None = Query(default=None, description="Filtre par formation"),
    type_condition: str | None = Query(default=None, description="Filtre par type de condition"),
    statut: PublicationStatut | None = Query(default=None, description="Filtre statut (responsable uniquement)"),
    officiel_uniquement: bool = Query(default=True, description="Si false, le responsable peut voir tous les statuts"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> ConditionAdmissionListResponse:
    responsable = _is_responsable(current_user)
    official_only = True if not responsable else officiel_uniquement
    # non-responsable cannot filter by arbitrary statut
    effective_statut = statut if responsable and not official_only else None
    return list_conditions(
        db,
        q=q,
        formation_id=formation_id,
        type_condition=type_condition,
        statut=effective_statut,
        official_only=official_only,
        page=page,
        limit=limit,
    )


@router.get("/{condition_id}", response_model=ConditionAdmissionRead, summary="Detail d'une condition d'admission")
def get_condition_endpoint(
    condition_id: UUID,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> ConditionAdmissionRead:
    responsable = _is_responsable(current_user)
    return get_condition(db, condition_id, official_only=not responsable)


@router.post(
    "",
    response_model=ConditionAdmissionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Creer une condition d'admission",
)
def create_condition_endpoint(
    data: ConditionAdmissionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> ConditionAdmissionRead:
    return create_condition(db, data, publisher_id=current_user.id)


@router.put(
    "/{condition_id}",
    response_model=ConditionAdmissionRead,
    summary="Modifier une condition d'admission",
)
def update_condition_endpoint(
    condition_id: UUID,
    data: ConditionAdmissionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> ConditionAdmissionRead:
    return update_condition(db, condition_id, data, publisher_id=current_user.id)


@router.post(
    "/{condition_id}/publier",
    response_model=ConditionAdmissionRead,
    summary="Publier une condition d'admission",
)
def publish_condition_endpoint(
    condition_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> ConditionAdmissionRead:
    return set_condition_status(db, condition_id, PublicationStatut.PUBLISHED, publisher_id=current_user.id)


@router.post(
    "/{condition_id}/depublier",
    response_model=ConditionAdmissionRead,
    summary="Depublier (remettre en brouillon) une condition d'admission",
)
def unpublish_condition_endpoint(
    condition_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> ConditionAdmissionRead:
    return set_condition_status(db, condition_id, PublicationStatut.DRAFT, publisher_id=current_user.id)


@router.post(
    "/{condition_id}/archiver",
    response_model=ConditionAdmissionRead,
    summary="Archiver une condition d'admission",
)
def archive_condition_endpoint(
    condition_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> ConditionAdmissionRead:
    return set_condition_status(db, condition_id, PublicationStatut.ARCHIVED, publisher_id=current_user.id)


@router.delete(
    "/{condition_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Supprimer une condition d'admission",
)
def delete_condition_endpoint(
    condition_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> None:
    delete_condition(db, condition_id)
