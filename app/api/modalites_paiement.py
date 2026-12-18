"""Routes - Modalites de paiement."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_optional_user, require_role
from app.db.session import Session, get_db
from app.models.publication import PublicationStatut
from app.models.user import User, UserRole
from app.schemas.modalite_paiement import (
    ModalitePaiementCreate,
    ModalitePaiementListResponse,
    ModalitePaiementRead,
    ModalitePaiementUpdate,
)
from app.services.modalite_paiement_service import (
    create_modalite_paiement,
    delete_modalite_paiement,
    get_modalite_paiement,
    list_modalites_paiement,
    set_modalite_paiement_status,
    update_modalite_paiement,
)

router = APIRouter(prefix="/modalites-paiement", tags=["Modalites de paiement"])


def _is_responsable(user: User | None) -> bool:
    return user is not None and user.role == UserRole.RESPONSABLE


@router.get("", response_model=ModalitePaiementListResponse, summary="Lister les modalites de paiement")
def list_modalites_endpoint(
    q: str | None = Query(default=None, description="Recherche type/description"),
    formation_id: UUID | None = Query(default=None),
    frais_scolarite_id: UUID | None = Query(default=None),
    type_paiement: str | None = Query(default=None),
    statut: PublicationStatut | None = Query(default=None, description="Filtre statut (responsable uniquement)"),
    officiel_uniquement: bool = Query(default=True, description="Si false, le responsable peut voir tous les statuts"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> ModalitePaiementListResponse:
    responsable = _is_responsable(current_user)
    official_only = True if not responsable else officiel_uniquement
    return list_modalites_paiement(
        db,
        q=q,
        formation_id=formation_id,
        frais_scolarite_id=frais_scolarite_id,
        type_paiement=type_paiement,
        statut=statut if responsable and not official_only else None,
        official_only=official_only,
        page=page,
        limit=limit,
    )


@router.get("/{modalite_id}", response_model=ModalitePaiementRead, summary="Detail d'une modalite de paiement")
def get_modalite_endpoint(
    modalite_id: UUID,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
) -> ModalitePaiementRead:
    return get_modalite_paiement(db, modalite_id, official_only=not _is_responsable(current_user))


@router.post("", response_model=ModalitePaiementRead, status_code=status.HTTP_201_CREATED, summary="Creer une modalite de paiement")
def create_modalite_endpoint(
    data: ModalitePaiementCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> ModalitePaiementRead:
    return create_modalite_paiement(db, data, publisher_id=current_user.id)


@router.put("/{modalite_id}", response_model=ModalitePaiementRead, summary="Modifier une modalite de paiement")
def update_modalite_endpoint(
    modalite_id: UUID,
    data: ModalitePaiementUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> ModalitePaiementRead:
    return update_modalite_paiement(db, modalite_id, data, publisher_id=current_user.id)


@router.post("/{modalite_id}/publier", response_model=ModalitePaiementRead, summary="Publier une modalite de paiement")
def publish_modalite_endpoint(
    modalite_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> ModalitePaiementRead:
    return set_modalite_paiement_status(db, modalite_id, PublicationStatut.PUBLISHED, publisher_id=current_user.id)


@router.post("/{modalite_id}/depublier", response_model=ModalitePaiementRead, summary="Depublier une modalite de paiement")
def unpublish_modalite_endpoint(
    modalite_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> ModalitePaiementRead:
    return set_modalite_paiement_status(db, modalite_id, PublicationStatut.DRAFT, publisher_id=current_user.id)


@router.post("/{modalite_id}/archiver", response_model=ModalitePaiementRead, summary="Archiver une modalite de paiement")
def archive_modalite_endpoint(
    modalite_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> ModalitePaiementRead:
    return set_modalite_paiement_status(db, modalite_id, PublicationStatut.ARCHIVED, publisher_id=current_user.id)


@router.delete("/{modalite_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Supprimer une modalite de paiement")
def delete_modalite_endpoint(
    modalite_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.RESPONSABLE)),
) -> None:
    delete_modalite_paiement(db, modalite_id)
