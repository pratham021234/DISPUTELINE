from __future__ import annotations

import secrets
import time

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.conversation import Conversation
from app.models.demo_account import DemoAccount
from app.services.conversation_state_machine import ConversationState
from app.services.event_service import EventService, EventStatus, EventType
from app.services.exceptions import (
    ConversationNotFoundError,
    DemoAccountNotFoundError,
    DisputeLineError,
)

DEMO_ACCOUNT_REFERENCE = "DEMO-ACCT-001"
ACTIVE_CONVERSATION_STATUS = "ACTIVE"


def _generate_session_reference() -> str:
    """Generate an opaque, unpredictable session identifier for demo conversation scoping."""
    return f"sess_{secrets.token_urlsafe(24)}"


class ConversationService:
    """Manages conversation creation, account scoping, and session ownership checks."""

    @staticmethod
    def _get_authorized_demo_account(db: Session) -> DemoAccount:
        account = db.scalar(
            select(DemoAccount).where(DemoAccount.account_reference == DEMO_ACCOUNT_REFERENCE)
        )
        if account is None:
            raise DemoAccountNotFoundError(DEMO_ACCOUNT_REFERENCE)
        return account

    @classmethod
    def create_conversation(cls, db: Session) -> Conversation:
        """Create a new conversation bound to the synthetic demo account."""
        started = time.perf_counter()
        account = cls._get_authorized_demo_account(db)

        for _attempt in range(3):
            session_ref = _generate_session_reference()
            conversation = Conversation(
                session_reference=session_ref,
                account_id=account.id,
                current_state=ConversationState.GREETING.value,
                status=ACTIVE_CONVERSATION_STATUS,
            )
            try:
                db.add(conversation)
                db.flush()

                duration_ms = int((time.perf_counter() - started) * 1000)
                EventService.record_event(
                    db,
                    conversation_id=conversation.id,
                    event_type=EventType.CONVERSATION_CREATED,
                    event_status=EventStatus.SUCCESS,
                    input_summary=f"account_ref={DEMO_ACCOUNT_REFERENCE}",
                    output_summary=f"state={ConversationState.GREETING.value}, status={ACTIVE_CONVERSATION_STATUS}",
                    duration_ms=duration_ms,
                )
                db.commit()
                db.refresh(conversation)
                return conversation
            except IntegrityError:
                db.rollback()
            except SQLAlchemyError as exc:
                db.rollback()
                raise DisputeLineError(
                    code="CONVERSATION_CREATION_FAILED",
                    message="Unable to create conversation due to a storage error.",
                    status_code=500,
                ) from exc

        raise DisputeLineError(
            code="SESSION_GENERATION_CONFLICT",
            message="Unable to allocate a unique conversation session reference.",
            status_code=500,
        )

    @classmethod
    def get_owned_conversation(cls, db: Session, session_reference: str) -> Conversation:
        """Resolve a conversation strictly within the authorized synthetic account scope."""
        normalized_ref = session_reference.strip()
        if not normalized_ref:
            raise ConversationNotFoundError()

        account = cls._get_authorized_demo_account(db)
        conversation = db.scalar(
            select(Conversation).where(
                Conversation.session_reference == normalized_ref,
                Conversation.account_id == account.id,
            )
        )
        if conversation is None:
            raise ConversationNotFoundError()
        return conversation
