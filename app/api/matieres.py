"""Routes - Matieres."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import require_role
from app.db.session import Session, get_db
from app.models.user import UserRole
from app.schemas.matiere import MatiereCreate, MatiereListResponse, MatiereRead, MatiereUpdate
from app.services.matiere_service import create_matiere, delete_matiere, get_matiere, list_matieres, update_matiere

router = APIRouter(prefix="/matieres", tags=["Matieres"])


@router.get("", response_model=MatiereListResponse, summary="Lister les matieres")
def list_matieres_endpoint(
    q: str | None = Query(default=None, description="Recherche par nom/code/description"),
    programme_id: UUID | None = Query(default=None, description="Filtre par programme"),
    semestre: int | None = Query(default=None, ge=1, le=12, description="Filtre par semestre"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> MatiereListResponse:
    return list_matieres(db, q=q, programme_id=programme_id, semestre=semestre, page=page, limit=limit)


@router.get("/{matiere_id}", response_model=MatiereRead, summary="Detail d'une matiere")
def get_matiere_endpoint(matiere_id: UUID, db: Session = Depends(get_db)) -> MatiereRead:
    return get_matiere(db, matiere_id)


@router.post(
    "",
    response_model=MatiereRead,
    status_code=status.HTTP_201_CREATED,
    summary="Creer une matiere",
    dependencies=[Depends(require_role(UserRole.RESPONSABLE))],
)
def create_matiere_endpoint(data: MatiereCreate, db: Session = Depends(get_db)) -> MatiereRead:
    return create_matiere(db, data)


@router.put(
    "/{matiere_id}",
    response_model=MatiereRead,
    summary="Modifier une matiere",
    dependencies=[Depends(require_role(UserRole.RESPONSABLE))],
)
def update_matiere_endpoint(matiere_id: UUID, data: MatiereUpdate, db: Session = Depends(get_db)) -> MatiereRead:
    return update_matiere(db, matiere_id, data)


@router.delete(
    "/{matiere_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Supprimer une matiere",
    dependencies=[Depends(require_role(UserRole.RESPONSABLE))],
)
def delete_matiere_endpoint(matiere_id: UUID, db: Session = Depends(get_db)) -> None:
    delete_matiere(db, matiere_id)
