from __future__ import annotations

from enum import Enum

from sqlalchemy.orm import Session

from app.models.agent_event import AgentEvent
from app.services.sensitive_data import redact_sensitive_text

_MAX_SUMMARY_LENGTH = 240


class EventType(str, Enum):
    """Standardized observable agent/workflow event types."""

    CONVERSATION_CREATED = "CONVERSATION_CREATED"
    MESSAGE_RECEIVED = "MESSAGE_RECEIVED"
    STATE_TRANSITION = "STATE_TRANSITION"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    TRANSACTION_SEARCH_STARTED = "TRANSACTION_SEARCH_STARTED"
    TRANSACTION_SEARCH_COMPLETED = "TRANSACTION_SEARCH_COMPLETED"
    TRANSACTION_SEARCH_EMPTY = "TRANSACTION_SEARCH_EMPTY"
    TRANSACTION_SELECTED = "TRANSACTION_SELECTED"
    UNDERSTANDING_STARTED = "UNDERSTANDING_STARTED"
    UNDERSTANDING_COMPLETED = "UNDERSTANDING_COMPLETED"
    UNDERSTANDING_FAILED = "UNDERSTANDING_FAILED"
    INVALID_MODEL_OUTPUT = "INVALID_MODEL_OUTPUT"
    ORCHESTRATION_STARTED = "ORCHESTRATION_STARTED"
    ORCHESTRATION_LEASE_RECOVERED = "ORCHESTRATION_LEASE_RECOVERED"
    ORCHESTRATION_LEASE_EXPIRED = "ORCHESTRATION_LEASE_EXPIRED"
    ORCHESTRATION_COMPLETED = "ORCHESTRATION_COMPLETED"
    ORCHESTRATION_FAILED = "ORCHESTRATION_FAILED"
    CONTEXT_UPDATED = "CONTEXT_UPDATED"
    CLARIFICATION_REQUESTED = "CLARIFICATION_REQUESTED"
    TRANSACTION_SEARCH_TRIGGERED = "TRANSACTION_SEARCH_TRIGGERED"
    TRANSACTION_CANDIDATES_PRESENTED = "TRANSACTION_CANDIDATES_PRESENTED"
    NO_TRANSACTIONS_FOUND = "NO_TRANSACTIONS_FOUND"
    EXPLANATION_COLLECTED = "EXPLANATION_COLLECTED"
    DRAFT_PREPARED = "DRAFT_PREPARED"
    DRAFT_CORRECTED = "DRAFT_CORRECTED"
    CONFIRMATION_REQUESTED = "CONFIRMATION_REQUESTED"
    CONFIRMATION_CONFIRMED = "CONFIRMATION_CONFIRMED"
    CONFIRMATION_CANCELLED = "CONFIRMATION_CANCELLED"
    CONFIRMATION_INVALIDATED = "CONFIRMATION_INVALIDATED"
    CONFIRMATION_EXPIRED = "CONFIRMATION_EXPIRED"
    DISPUTE_CASE_CREATED = "DISPUTE_CASE_CREATED"


class EventStatus(str, Enum):
    """Standardized execution status values for AgentEvent."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


def sanitize_summary(text: str | None) -> str | None:
    """Redact potential sensitive patterns and bound summary length for safe audit logging."""
    if text is None:
        return None
    cleaned = redact_sensitive_text(" ".join(text.split()))
    if len(cleaned) > _MAX_SUMMARY_LENGTH:
        return cleaned[: _MAX_SUMMARY_LENGTH - 3] + "..."
    return cleaned


class EventService:
    """Persists observable workflow events onto a conversation's audit trail."""

    @staticmethod
    def record_event(
        db: Session,
        *,
        conversation_id: int,
        event_type: EventType,
        event_status: EventStatus,
        input_summary: str | None = None,
        output_summary: str | None = None,
        error_code: str | None = None,
        duration_ms: int | None = None,
    ) -> AgentEvent:
        """Create and stage an AgentEvent record in the current database transaction."""
        event = AgentEvent(
            conversation_id=conversation_id,
            event_type=event_type.value,
            event_status=event_status.value,
            input_summary=sanitize_summary(input_summary),
            output_summary=sanitize_summary(output_summary),
            error_code=error_code,
            duration_ms=duration_ms,
        )
        db.add(event)
        return event
