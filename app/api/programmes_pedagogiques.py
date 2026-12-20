"""Routes - Programmes pedagogiques."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import require_role
from app.db.session import Session, get_db
from app.models.user import UserRole
from app.schemas.programme_pedagogique import (
    ProgrammePedagogiqueCreate,
    ProgrammePedagogiqueListResponse,
    ProgrammePedagogiqueRead,
    ProgrammePedagogiqueUpdate,
)
from app.services.programme_pedagogique_service import (
    create_programme,
    delete_programme,
    get_programme,
    list_programmes,
    update_programme,
)

router = APIRouter(prefix="/programmes-pedagogiques", tags=["Programmes pedagogiques"])


@router.get("", response_model=ProgrammePedagogiqueListResponse, summary="Lister les programmes pedagogiques")
def list_programmes_endpoint(
    q: str | None = Query(default=None, description="Recherche par titre/description/niveau"),
    formation_id: UUID | None = Query(default=None, description="Filtre par formation"),
    specialite_id: UUID | None = Query(default=None, description="Filtre par specialite"),
    niveau: str | None = Query(default=None, description="Filtre par niveau"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> ProgrammePedagogiqueListResponse:
    return list_programmes(
        db, q=q, formation_id=formation_id, specialite_id=specialite_id, niveau=niveau, page=page, limit=limit
    )


@router.get("/{programme_id}", response_model=ProgrammePedagogiqueRead, summary="Detail d'un programme pedagogique")
def get_programme_endpoint(programme_id: UUID, db: Session = Depends(get_db)) -> ProgrammePedagogiqueRead:
    return get_programme(db, programme_id)


@router.post(
    "",
    response_model=ProgrammePedagogiqueRead,
    status_code=status.HTTP_201_CREATED,
    summary="Creer un programme pedagogique",
    dependencies=[Depends(require_role(UserRole.RESPONSABLE))],
)
def create_programme_endpoint(data: ProgrammePedagogiqueCreate, db: Session = Depends(get_db)) -> ProgrammePedagogiqueRead:
    return create_programme(db, data)


@router.put(
    "/{programme_id}",
    response_model=ProgrammePedagogiqueRead,
    summary="Modifier un programme pedagogique",
    dependencies=[Depends(require_role(UserRole.RESPONSABLE))],
)
def update_programme_endpoint(
    programme_id: UUID, data: ProgrammePedagogiqueUpdate, db: Session = Depends(get_db)
) -> ProgrammePedagogiqueRead:
    return update_programme(db, programme_id, data)


@router.delete(
    "/{programme_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Supprimer un programme pedagogique",
    dependencies=[Depends(require_role(UserRole.RESPONSABLE))],
)
def delete_programme_endpoint(programme_id: UUID, db: Session = Depends(get_db)) -> None:
    delete_programme(db, programme_id)
