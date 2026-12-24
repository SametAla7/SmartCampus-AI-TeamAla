"""Routes - Equivalences academiques."""

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.equivalence import DemandeEquivalenceCreate, DemandeEquivalenceRead, EquivalenceDecision
from app.services.equivalence_service import analyze, create_demande, decide, get_for_user, list_for_user

router = APIRouter(prefix="/equivalences", tags=["Equivalences"])


@router.post("", response_model=DemandeEquivalenceRead, status_code=status.HTTP_201_CREATED)
def create_equivalence_endpoint(data: DemandeEquivalenceCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return create_demande(db, user, data)


@router.get("", response_model=list[DemandeEquivalenceRead])
def list_equivalences_endpoint(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return list_for_user(db, user)


@router.get("/{demande_id}", response_model=DemandeEquivalenceRead)
def get_equivalence_endpoint(demande_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return get_for_user(db, demande_id, user)


@router.post("/{demande_id}/analyze", response_model=DemandeEquivalenceRead)
def analyze_equivalence_endpoint(demande_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return analyze(db, demande_id, user)


@router.post("/{demande_id}/decision", response_model=DemandeEquivalenceRead)
def decide_equivalence_endpoint(demande_id: UUID, body: EquivalenceDecision, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return decide(db, demande_id, user, body.accepter, body.commentaire)
