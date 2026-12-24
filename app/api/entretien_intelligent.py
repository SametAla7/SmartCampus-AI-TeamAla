"""Routes - Banque de questions, entretien interactif et rapport de compétences."""

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_current_user
from app.db.session import Session, get_db
from app.models.entretien_intelligent import DifficulteQuestion
from app.models.user import User, UserRole
from app.schemas.entretien_intelligent import (
    EntretienStart,
    QuestionBanqueRead,
    QuestionCreate,
    RapportCompetences,
    ReponseSubmit,
)
from app.services import entretien_intelligent_service as service

router = APIRouter(prefix="/entretien-intelligent", tags=["Entretien intelligent"])


@router.get("/questions", response_model=list[QuestionBanqueRead], summary="Consulter la banque de questions et critères par formation")
def list_questions_endpoint(
    parcours_id: Optional[UUID] = None,
    competence: Optional[str] = None,
    difficulte: Optional[DifficulteQuestion] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[QuestionBanqueRead]:
    return [QuestionBanqueRead(**q) for q in service.list_questions(db, user, parcours_id, competence, difficulte)]


@router.post("/questions", response_model=QuestionBanqueRead, status_code=status.HTTP_201_CREATED, summary="Enregistrer une question, sa réponse de référence et ses critères")
def create_question_endpoint(
    data: QuestionCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> QuestionBanqueRead:
    return QuestionBanqueRead(**service.create_question(db, user, data))


@router.delete("/questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Désactiver une question de la banque")
def deactivate_question_endpoint(
    question_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    service.deactivate_question(db, user, question_id)


@router.post("/sessions", status_code=status.HTTP_201_CREATED, summary="Démarrer un entretien adapté à la formation souhaitée")
def start_session_endpoint(
    data: EntretienStart,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return service.start_session(db, user, data)


@router.get("/sessions", summary="Lister les entretiens (session courante et historique)")
def list_sessions_endpoint(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    return service.list_sessions(db, user)


@router.get("/sessions/{session_id}", summary="Consulter la progression et la question courante")
def get_session_endpoint(
    session_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    session = service.get_session_for_user(db, session_id, user)
    return service._vers_state(db, session)


@router.post("/sessions/{session_id}/reponses", summary="Enregistrer une réponse et obtenir la question suivante ou le rapport")
def submit_answer_endpoint(
    session_id: UUID,
    data: ReponseSubmit,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    session = service.get_session_for_user(db, session_id, user)
    if user.role != UserRole.CANDIDAT or session.candidat_id != user.id:
        from app.core.errors import forbidden
        raise forbidden("FORBIDDEN_ROLE", "Seul le candidat peut répondre à son entretien.")
    return service.submit_answer(db, session, data.reponse)


@router.get("/sessions/{session_id}/rapport", response_model=RapportCompetences, summary="Synthèse du niveau, points forts, difficultés et réponses non fiables")
def get_report_endpoint(
    session_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RapportCompetences:
    return service.get_report(db, session_id, user)
