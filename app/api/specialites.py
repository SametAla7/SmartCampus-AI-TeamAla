"""Routes - Specialites."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import require_role
from app.db.session import Session, get_db
from app.models.user import UserRole
from app.schemas.specialite import SpecialiteCreate, SpecialiteListResponse, SpecialiteRead, SpecialiteUpdate
from app.services.specialite_service import (
    create_specialite,
    delete_specialite,
    get_specialite,
    list_specialites,
    update_specialite,
)

router = APIRouter(prefix="/specialites", tags=["Specialites"])


@router.get("", response_model=SpecialiteListResponse, summary="Lister les specialites")
def list_specialites_endpoint(
    q: str | None = Query(default=None, description="Recherche par nom/code/description"),
    formation_id: UUID | None = Query(default=None, description="Filtre par formation"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> SpecialiteListResponse:
    return list_specialites(db, q=q, formation_id=formation_id, page=page, limit=limit)


@router.get("/{specialite_id}", response_model=SpecialiteRead, summary="Detail d'une specialite")
def get_specialite_endpoint(specialite_id: UUID, db: Session = Depends(get_db)) -> SpecialiteRead:
    return get_specialite(db, specialite_id)


@router.post(
    "",
    response_model=SpecialiteRead,
    status_code=status.HTTP_201_CREATED,
    summary="Creer une specialite",
    dependencies=[Depends(require_role(UserRole.RESPONSABLE))],
)
def create_specialite_endpoint(data: SpecialiteCreate, db: Session = Depends(get_db)) -> SpecialiteRead:
    return create_specialite(db, data)


@router.put(
    "/{specialite_id}",
    response_model=SpecialiteRead,
    summary="Modifier une specialite",
    dependencies=[Depends(require_role(UserRole.RESPONSABLE))],
)
def update_specialite_endpoint(specialite_id: UUID, data: SpecialiteUpdate, db: Session = Depends(get_db)) -> SpecialiteRead:
    return update_specialite(db, specialite_id, data)


@router.delete(
    "/{specialite_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Supprimer une specialite",
    dependencies=[Depends(require_role(UserRole.RESPONSABLE))],
)
def delete_specialite_endpoint(specialite_id: UUID, db: Session = Depends(get_db)) -> None:
    delete_specialite(db, specialite_id)
