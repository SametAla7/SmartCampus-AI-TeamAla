"""Routes - Agent guidé (préinscription et réservation avec confirmation)."""

from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.api.deps import get_current_user
from app.db.session import Session, get_db
from app.models.user import User
from app.schemas.agent import (
    AgentConfirmation,
    AgentFieldUpdate,
    AgentMessageCreate,
    AgentSessionCreate,
    AgentSessionRead,
    AgentTurnResponse,
)
from app.services import agent_service

router = APIRouter(prefix="/agent", tags=["Agent guidé"])


@router.post("/sessions", response_model=AgentSessionRead, status_code=status.HTTP_201_CREATED, summary="Démarrer une session guidée avec l'agent")
def start_session_endpoint(
    data: AgentSessionCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentSessionRead:
    return agent_service.start_session(db, user, data)


@router.get("/sessions", response_model=list[AgentSessionRead], summary="Lister ses sessions avec l'agent")
def list_sessions_endpoint(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[AgentSessionRead]:
    return agent_service.list_sessions(db, user)


@router.get("/sessions/{session_id}", response_model=AgentSessionRead, summary="Consulter l'état d'une session agent")
def get_session_endpoint(session_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> AgentSessionRead:
    return agent_service._vers_read(agent_service.get_session_for_user(db, session_id, user))


@router.post("/sessions/{session_id}/champs", response_model=AgentSessionRead, summary="Renseigner un champ via l'outil de préinscription / réservation")
def set_field_endpoint(
    session_id: UUID,
    data: AgentFieldUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentSessionRead:
    session = agent_service.get_session_for_user(db, session_id, user)
    return agent_service.set_field(db, session, data.champ, data.valeur)


@router.post("/sessions/{session_id}/messages", response_model=AgentTurnResponse, summary="Échanger un message avec l'agent guidé")
def send_message_endpoint(
    session_id: UUID,
    data: AgentMessageCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentTurnResponse:
    session = agent_service.get_session_for_user(db, session_id, user)
    read, reponse = agent_service.send_message(db, session, data.contenu)
    return AgentTurnResponse(session=read, reponse=reponse)


@router.post("/sessions/{session_id}/recapitulatif", response_model=AgentSessionRead, summary="Demander le récapitulatif et la confirmation avant enregistrement")
def recap_endpoint(session_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> AgentSessionRead:
    session = agent_service.get_session_for_user(db, session_id, user)
    return agent_service.request_recap(db, session)


@router.post("/sessions/{session_id}/confirmation", response_model=AgentSessionRead, summary="Confirmer ou refuser l'enregistrement")
def confirm_endpoint(
    session_id: UUID,
    data: AgentConfirmation,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentSessionRead:
    session = agent_service.get_session_for_user(db, session_id, user)
    return agent_service.confirm(db, session, data.confirmer)
