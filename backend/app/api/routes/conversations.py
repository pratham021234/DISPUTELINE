from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.conversation import Conversation
from app.schemas.conversation import (
    ConversationResponse,
    MessageCreateRequest,
    MessageListResponse,
    MessageResponse,
)
from app.services.conversation_service import ConversationService
from app.services.message_service import MessageService

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])


def get_owned_conversation_dep(
    session_reference: str,
    db: Session = Depends(get_db),
) -> Conversation:
    """Resolve and enforce ownership of a conversation by its session reference."""
    return ConversationService.get_owned_conversation(db, session_reference)


@router.post(
    "",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    db: Session = Depends(get_db),
) -> ConversationResponse:
    """Start a new dispute intake conversation bound to the synthetic demo account."""
    conversation = ConversationService.create_conversation(db)
    return ConversationResponse.model_validate(conversation)


@router.get(
    "/{session_reference}",
    response_model=ConversationResponse,
)
def get_conversation(
    conversation: Conversation = Depends(get_owned_conversation_dep),
) -> ConversationResponse:
    """Retrieve current state and status for an owned conversation session."""
    return ConversationResponse.model_validate(conversation)


@router.post(
    "/{session_reference}/messages",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_message(
    payload: MessageCreateRequest,
    conversation: Conversation = Depends(get_owned_conversation_dep),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Validate and persist a customer message onto an owned conversation."""
    message = MessageService.add_customer_message(
        db,
        conversation,
        role=payload.role,
        content=payload.content,
    )
    return MessageResponse.model_validate(message)


@router.get(
    "/{session_reference}/messages",
    response_model=MessageListResponse,
)
def list_messages(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    conversation: Conversation = Depends(get_owned_conversation_dep),
    db: Session = Depends(get_db),
) -> MessageListResponse:
    """Return chronological message history for an owned conversation."""
    items, total = MessageService.list_messages(
        db,
        conversation,
        limit=limit,
        offset=offset,
    )
    return MessageListResponse(
        session_reference=conversation.session_reference,
        current_state=conversation.current_state,
        status=conversation.status,
        messages=[MessageResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(items)) < total,
    )
