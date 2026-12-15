"""Routes - Conversations et messages du chatbot."""

from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.api.deps import get_current_user
from app.core.errors import forbidden, service_unavailable
from app.db.session import Session, get_db
from app.models.user import User, UserRole
from app.schemas.conversation import (
    ConversationDetailResponse,
    ConversationRead,
    MessageCreate,
    MessageRead,
    MessageWithReferencesRead,
    DocumentReference,
)
from app.services import chatbot_service
from app.services.conversation_service import (
    create_conversation,
    create_message,
    get_conversation_for_user,
    list_messages,
)

router = APIRouter(prefix="/conversations", tags=["Conversations"])


@router.post("", response_model=ConversationRead, status_code=status.HTTP_201_CREATED, summary="Creation d'une conversation candidat / chatbot")
def create_conversation_endpoint(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> ConversationRead:
    if user.role != UserRole.CANDIDAT:
        raise forbidden("FORBIDDEN_ROLE", "Seuls les candidats peuvent creer des conversations avec le chatbot.")
    conversation = create_conversation(db, user)
    return ConversationRead.model_validate(conversation)


@router.get("/{conversation_id}", response_model=ConversationDetailResponse, summary="Consultation d'une conversation (candidat proprietaire ou admin)")
def get_conversation_endpoint(conversation_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> ConversationDetailResponse:
    conversation = get_conversation_for_user(db, conversation_id, user)
    messages = list_messages(db, conversation.id)
    return ConversationDetailResponse(
        id=conversation.id,
        candidat_id=conversation.candidat_id,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=[MessageRead.model_validate(m) for m in messages],
    )


@router.post(
    "/{conversation_id}/messages",
    response_model=MessageWithReferencesRead,
    status_code=status.HTTP_201_CREATED,
    summary="Envoi d'un message au chatbot avec références des documents sources"
)
def send_message_endpoint(
    conversation_id: UUID,
    message_create: MessageCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageWithReferencesRead:
    conversation = get_conversation_for_user(db, conversation_id, user)
    if not chatbot_service.is_chatbot_configured():
        raise service_unavailable("CHATBOT_NOT_CONFIGURED", "Le chatbot n'est pas configure pour le moment.")
    history = list_messages(db, conversation.id)
    sent_message = create_message(db, conversation, user.id, message_create.contenu)
    reply, chunks = chatbot_service.generate_reply(
        conversation,
        message_create.contenu,
        history=history,
        db=db,
    )

    # Créer le message de réponse de l'assistant
    assistant_message = None
    if reply:
        assistant_message = create_message(db, conversation, None, reply, est_assistant=True)

    # Construire les références de documents à partir des chunks
    sources: list[DocumentReference] = []
    no_reliable_source = False

    if chunks:
        for chunk in chunks:
            # Extraire les informations du chunk
            chunk_id = chunk.get("chunk_id")
            document_id = chunk.get("document_id")
            document_titre = chunk.get("document_titre") or chunk.get("title") or "Document sans titre"
            institution = chunk.get("institution")
            chunk_type = chunk.get("chunk_type")
            publication = chunk.get("publication")
            score = float(chunk.get("score", 0.0))
            content = chunk.get("content") or ""
            extrait = content[:300] + ("..." if len(content) > 300 else "")

            sources.append(DocumentReference(
                chunk_id=chunk_id,
                document_id=document_id,
                document_titre=document_titre,
                institution=institution,
                chunk_type=chunk_type,
                publication=publication,
                score=score,
                extrait=extrait,
            ))
    else:
        # Aucun chunk trouvé = aucun passage fiable
        no_reliable_source = True

    if assistant_message:
        # Créer le dictionnaire de base à partir du message assistant
        base_data = {
            "id": assistant_message.id,
            "conversation_id": assistant_message.conversation_id,
            "sender_id": assistant_message.sender_id,
            "contenu": assistant_message.contenu,
            "est_assistant": assistant_message.est_assistant,
            "created_at": assistant_message.created_at,
            "sources": sources,
            "no_reliable_source": no_reliable_source,
        }
        return MessageWithReferencesRead(**base_data)

    # Fallback si pas de réponse (ne devrait pas arriver normalement)
    return MessageWithReferencesRead(
        id=sent_message.id,
        conversation_id=sent_message.conversation_id,
        sender_id=sent_message.sender_id,
        contenu=sent_message.contenu,
        est_assistant=False,
        created_at=sent_message.created_at,
        sources=[],
        no_reliable_source=True,
    )


@router.get("/{conversation_id}/messages", response_model=list[MessageRead], summary="Historique des messages")
def list_messages_endpoint(conversation_id: UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[MessageRead]:
    conversation = get_conversation_for_user(db, conversation_id, user)
    messages = list_messages(db, conversation.id)
    return [MessageRead.model_validate(m) for m in messages]
