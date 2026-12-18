"""Routes - Frais de scolarite."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_optional_user, require_role
from app.db.session import Session, get_db
from app.models.publication import PublicationStatut
from app.models.user import User, UserRole
from app.schemas.frais_scolarite import (
    FraisScolariteCreate,
    FraisScolariteListResponse,
    FraisScolariteRead,
    FraisScolariteUpdate,
)
from app.services.frais_scolarite_service import (
    create_frais_scolarite,
    delete_frais_scolarite,
    get_frais_scolarite,
    list_frais_scolarite,
    set_frais_scolarite_status,
    update_frais_scolarite,
)

router = APIRouter(prefix="/frais-scolarite", tags=["Frais de scolarite"])


def _is_responsable(user: User | None) -> bool:
    return user is not None and user.role == UserRole.RESPONSABLE


@router.get("", response_model=FraisScolariteListResponse, summary="Lister les frais de scolarite")
def list_frais_endpoint(
    q: str | None = Query(default=None, description="Recherche description/annee/devise"),
    formation_id: UUID | None = Query(default=None),
    annee_universitaire: str | None = Query(default=None),
    montant_min: float | None = Query(default=None, ge=0),
    montant_max: float | None = Query(default=None, ge=0),
    statut: PublicationStatut | None = Query(default=None, description="Filtre statut (responsable uniquement)"),
    officiel_uniquement: bool = Query(default=True, description="Si false, le responsable peut voir tous les statuts"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> FraisScolariteListResponse:
    responsable = _is_responsable(current_user)
    official_only = True if not responsable else officiel_uniquement
    return list_frais_scolarite(
        db,
        q=q,
        formation_id=formation_id,
        annee_universitaire=annee_universitaire,
        montant_min=montant_min,
        montant_max=montant_max,
        statut=statut if responsable and not official_only else None,
        official_only=official_only,
        page=page,
        limit=limit,
    )


@router.get("/{frais_id}", response_model=FraisScolariteRead, summary="Detail des frais de scolarite")
def get_frais_endpoint(
    frais_id: UUID,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> FraisScolariteRead:
    return get_frais_scolarite(db, frais_id, official_only=not _is_responsable(current_user))


@router.post("", response_model=FraisScolariteRead, status_code=status.HTTP_201_CREATED, summary="Creer des frais de scolarite")
def create_frais_endpoint(
    data: FraisScolariteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> FraisScolariteRead:
    return create_frais_scolarite(db, data, publisher_id=current_user.id)


@router.put("/{frais_id}", response_model=FraisScolariteRead, summary="Modifier des frais de scolarite")
def update_frais_endpoint(
    frais_id: UUID,
    data: FraisScolariteUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> FraisScolariteRead:
    return update_frais_scolarite(db, frais_id, data, publisher_id=current_user.id)


@router.post("/{frais_id}/publier", response_model=FraisScolariteRead, summary="Publier des frais de scolarite")
def publish_frais_endpoint(
    frais_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> FraisScolariteRead:
    return set_frais_scolarite_status(db, frais_id, PublicationStatut.PUBLISHED, publisher_id=current_user.id)


@router.post("/{frais_id}/depublier", response_model=FraisScolariteRead, summary="Depublier des frais de scolarite")
def unpublish_frais_endpoint(
    frais_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> FraisScolariteRead:
    return set_frais_scolarite_status(db, frais_id, PublicationStatut.DRAFT, publisher_id=current_user.id)


@router.post("/{frais_id}/archiver", response_model=FraisScolariteRead, summary="Archiver des frais de scolarite")
def archive_frais_endpoint(
    frais_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> FraisScolariteRead:
    return set_frais_scolarite_status(db, frais_id, PublicationStatut.ARCHIVED, publisher_id=current_user.id)


@router.delete("/{frais_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer des frais de scolarite")
def delete_frais_endpoint(
    frais_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> None:
    delete_frais_scolarite(db, frais_id)
