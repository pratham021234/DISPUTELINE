from __future__ import annotations

import time
from typing import NoReturn

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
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
from app.services.exceptions import (
    ConversationTerminalError,
    DisputeLineError,
    MessageValidationError,
)
from app.services.sensitive_data import (
    detect_credential_solicitation,
    detect_sensitive_data,
)

MAX_MESSAGE_LENGTH = 2000
ALLOWED_PUBLIC_ROLES: frozenset[str] = frozenset({"customer"})
_TERMINAL_STATE_VALUES: frozenset[str] = frozenset(state.value for state in TERMINAL_STATES)


class MessageService:
    """Validates, normalizes, persists, and retrieves messages for an owned conversation."""

    @staticmethod
    def _record_rejection_and_raise(
        db: Session,
        *,
        conversation_id: int,
        input_summary: str,
        output_summary: str,
        exc: DisputeLineError,
    ) -> NoReturn:
        """Roll back any staged work, persist only the safe VALIDATION_FAILED audit record, and raise."""
        db.rollback()
        EventService.record_event(
            db,
            conversation_id=conversation_id,
            event_type=EventType.VALIDATION_FAILED,
            event_status=EventStatus.FAILED,
            input_summary=input_summary,
            output_summary=output_summary,
            error_code=exc.code,
        )
        db.commit()
        raise exc

    @classmethod
    def validate_and_normalize(
        cls,
        db: Session,
        conversation: Conversation,
        *,
        role: str,
        content: str,
    ) -> str:
        """Validate public role, secret safety, and content bounds before persistence."""
        if conversation.current_state in _TERMINAL_STATE_VALUES:
            cls._record_rejection_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"role={role}, length={len(content)}",
                output_summary=f"Rejected message in terminal state '{conversation.current_state}'",
                exc=ConversationTerminalError(conversation.current_state),
            )

        normalized_role = role.strip().lower()
        if normalized_role not in ALLOWED_PUBLIC_ROLES:
            cls._record_rejection_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"role={normalized_role}",
                output_summary="Rejected disallowed message role on public endpoint",
                exc=MessageValidationError(
                    "Only 'customer' messages may be submitted to this endpoint.",
                    error_code="DISALLOWED_MESSAGE_ROLE",
                ),
            )

        if "\x00" in content:
            cls._record_rejection_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"role={normalized_role}, length={len(content)}",
                output_summary="Rejected message containing null byte",
                exc=MessageValidationError(
                    "Message contains invalid control characters.",
                    error_code="INVALID_MESSAGE_CHARACTERS",
                ),
            )

        # Normalize line endings and outer whitespace without altering wording or meaning.
        normalized_content = content.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not normalized_content:
            cls._record_rejection_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"role={normalized_role}, length=0",
                output_summary="Rejected empty or whitespace-only message",
                exc=MessageValidationError(
                    "Message content must not be empty or whitespace-only.",
                    error_code="EMPTY_MESSAGE",
                ),
            )

        if len(normalized_content) > MAX_MESSAGE_LENGTH:
            cls._record_rejection_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"role={normalized_role}, length={len(normalized_content)}",
                output_summary=f"Rejected message exceeding {MAX_MESSAGE_LENGTH} characters",
                exc=MessageValidationError(
                    f"Message content must not exceed {MAX_MESSAGE_LENGTH} characters.",
                    error_code="MESSAGE_TOO_LONG",
                ),
            )

        sensitive_match = detect_sensitive_data(normalized_content)
        if sensitive_match.found:
            categories_label = ",".join(sensitive_match.categories)
            cls._record_rejection_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"role={normalized_role}, length={len(normalized_content)}",
                output_summary=f"Rejected message containing potential sensitive credentials ({categories_label})",
                exc=MessageValidationError(
                    "For your security, do not share OTPs, PINs, CVVs, passwords, or full card numbers. "
                    "Please rephrase your message without sensitive credentials.",
                    error_code="SENSITIVE_DATA_REJECTED",
                ),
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
        """Atomically persist a validated customer message, transition GREETING if needed, and log events."""
        started = time.perf_counter()
        normalized_content = cls.validate_and_normalize(
            db,
            conversation,
            role=role,
            content=content,
        )

        try:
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
        except DisputeLineError:
            db.rollback()
            raise
        except SQLAlchemyError as exc:
            db.rollback()
            raise DisputeLineError(
                code="MESSAGE_PERSISTENCE_FAILED",
                message="Unable to persist message due to a storage error.",
                status_code=500,
            ) from exc

    @staticmethod
    def add_assistant_message(
        db: Session,
        conversation: Conversation,
        *,
        content: str,
        commit: bool = False,
    ) -> Message:
        """Trusted internal method to persist a backend-approved assistant message."""
        normalized = content.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not normalized:
            raise DisputeLineError(
                code="ASSISTANT_MESSAGE_INVALID",
                message="Assistant message cannot be empty.",
                status_code=500,
            )
        if detect_sensitive_data(normalized).found or detect_credential_solicitation(normalized):
            raise DisputeLineError(
                code="ASSISTANT_MESSAGE_UNSAFE",
                message="Blocked unsafe assistant message content.",
                status_code=500,
            )

        message = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=normalized,
        )
        db.add(message)
        conversation.updated_at = utc_now()
        db.flush()
        if commit:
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
        total = (
            db.scalar(
                select(func.count(Message.id)).where(Message.conversation_id == conversation.id)
            )
            or 0
        )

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
