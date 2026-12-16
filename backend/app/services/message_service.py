from __future__ import annotations

import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.base import utc_now
from app.models.conversation import Conversation
from app.models.message import Message
from app.services.conversation_state_machine import (
    TERMINAL_STATES,
    ConversationState,
    ConversationStateMachine,
)
from app.services.event_service import EventService, EventStatus, EventType
from app.services.exceptions import ConversationTerminalError, MessageValidationError

MAX_MESSAGE_LENGTH = 2000
ALLOWED_PUBLIC_ROLES: frozenset[str] = frozenset({"customer"})


class MessageService:
    """Validates, normalizes, persists, and retrieves messages for an owned conversation."""

    @staticmethod
    def validate_and_normalize(
        db: Session,
        conversation: Conversation,
        *,
        role: str,
        content: str,
    ) -> str:
        """Validate public role and message content; record VALIDATION_FAILED on rejection."""
        try:
            current_state = ConversationStateMachine.parse_state(conversation.current_state)
        except Exception:
            current_state = None

        if current_state in TERMINAL_STATES:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"role={role}, length={len(content)}",
                output_summary=f"Rejected message in terminal state '{conversation.current_state}'",
                error_code="CONVERSATION_TERMINAL_STATE",
            )
            db.commit()
            raise ConversationTerminalError(conversation.current_state)

        normalized_role = role.strip().lower()
        if normalized_role not in ALLOWED_PUBLIC_ROLES:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"role={normalized_role}",
                output_summary="Rejected disallowed message role on public endpoint",
                error_code="DISALLOWED_MESSAGE_ROLE",
            )
            db.commit()
            raise MessageValidationError(
                "Only 'customer' messages may be submitted to this endpoint.",
                error_code="DISALLOWED_MESSAGE_ROLE",
            )

        if "\x00" in content:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"role={normalized_role}, length={len(content)}",
                output_summary="Rejected message containing null byte",
                error_code="INVALID_MESSAGE_CHARACTERS",
            )
            db.commit()
            raise MessageValidationError(
                "Message contains invalid control characters.",
                error_code="INVALID_MESSAGE_CHARACTERS",
            )

        # Normalize line endings and outer whitespace without altering wording or meaning.
        normalized_content = content.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not normalized_content:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"role={normalized_role}, length=0",
                output_summary="Rejected empty or whitespace-only message",
                error_code="EMPTY_MESSAGE",
            )
            db.commit()
            raise MessageValidationError(
                "Message content must not be empty or whitespace-only.",
                error_code="EMPTY_MESSAGE",
            )

        if len(normalized_content) > MAX_MESSAGE_LENGTH:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"role={normalized_role}, length={len(normalized_content)}",
                output_summary=f"Rejected message exceeding {MAX_MESSAGE_LENGTH} characters",
                error_code="MESSAGE_TOO_LONG",
            )
            db.commit()
            raise MessageValidationError(
                f"Message content must not exceed {MAX_MESSAGE_LENGTH} characters.",
                error_code="MESSAGE_TOO_LONG",
            )

        return normalized_content

    @classmethod
    def add_customer_message(
        cls,
        db: Session,
        conversation: Conversation,
        *,
        role: str,
        content: str,
    ) -> Message:
        """Persist a validated customer message, advance GREETING -> ISSUE_COLLECTION, and log events."""
        started = time.perf_counter()
        normalized_content = cls.validate_and_normalize(
            db,
            conversation,
            role=role,
            content=content,
        )

        message = Message(
            conversation_id=conversation.id,
            role="customer",
            content=normalized_content,
        )
        db.add(message)
        conversation.updated_at = utc_now()

        if conversation.current_state == ConversationState.GREETING.value:
            ConversationStateMachine.transition(
                db,
                conversation,
                ConversationState.ISSUE_COLLECTION,
                reason="Customer submitted initial message",
            )

        db.flush()
        duration_ms = int((time.perf_counter() - started) * 1000)
        EventService.record_event(
            db,
            conversation_id=conversation.id,
            event_type=EventType.MESSAGE_RECEIVED,
            event_status=EventStatus.SUCCESS,
            input_summary=f"role=customer, length={len(normalized_content)}",
            output_summary=f"Persisted message_id={message.id}, state={conversation.current_state}",
            duration_ms=duration_ms,
        )
        db.commit()
        db.refresh(message)
        return message

    @staticmethod
    def list_messages(
        db: Session,
        conversation: Conversation,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Message], int]:
        """Return chronological messages and total count for a single owned conversation."""
        total = db.scalar(
            select(func.count(Message.id)).where(Message.conversation_id == conversation.id)
        ) or 0

        items = list(
            db.scalars(
                select(Message)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.created_at.asc(), Message.id.asc())
                .offset(offset)
                .limit(limit)
            ).all()
        )
        return items, total
