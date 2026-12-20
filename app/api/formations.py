"""Routes - Formations (gestion academique)."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import require_role
from app.db.session import Session, get_db
from app.models.user import UserRole
from app.schemas.formation import FormationCreate, FormationListResponse, FormationRead, FormationUpdate
from app.services.formation_service import (
    create_formation,
    delete_formation,
    get_formation,
    list_formations,
    update_formation,
)

router = APIRouter(prefix="/formations", tags=["Formations"])


@router.get("", response_model=FormationListResponse, summary="Lister les formations")
def list_formations_endpoint(
    q: str | None = Query(default=None, description="Recherche par nom ou description"),
    etablissement: str | None = Query(default=None, description="Filtre IIT/ISB"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> FormationListResponse:
    return list_formations(db, q=q, etablissement=etablissement, page=page, limit=limit)


@router.get("/{formation_id}", response_model=FormationRead, summary="Detail d'une formation")
def get_formation_endpoint(formation_id: UUID, db: Session = Depends(get_db)) -> FormationRead:
    return get_formation(db, formation_id)


@router.post(
    "",
    response_model=FormationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Creer une formation",
    dependencies=[Depends(require_role(UserRole.RESPONSABLE))],
)
def create_formation_endpoint(data: FormationCreate, db: Session = Depends(get_db)) -> FormationRead:
    return create_formation(db, data)


@router.put(
    "/{formation_id}",
    response_model=FormationRead,
    summary="Modifier une formation",
    dependencies=[Depends(require_role(UserRole.RESPONSABLE))],
)
def update_formation_endpoint(formation_id: UUID, data: FormationUpdate, db: Session = Depends(get_db)) -> FormationRead:
    return update_formation(db, formation_id, data)


@router.delete(
    "/{formation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Supprimer une formation",
    dependencies=[Depends(require_role(UserRole.RESPONSABLE))],
)
def delete_formation_endpoint(formation_id: UUID, db: Session = Depends(get_db)) -> None:
    delete_formation(db, formation_id)
