from __future__ import annotations

import re
from enum import Enum

from sqlalchemy.orm import Session

from app.models.agent_event import AgentEvent

_MAX_SUMMARY_LENGTH = 240
_SENSITIVE_PATTERNS = (
    # Mask long digit runs (potential card/account numbers) while preserving short IDs/amounts
    re.compile(r"\b\d{12,19}\b"),
    # Redact explicit OTP / PIN / CVV / password mentions followed by digits/tokens
    re.compile(r"(?i)\b(otp|upi\s*pin|atm\s*pin|pin|cvv|password)\b\s*[:=]?\s*\S+"),
)


class EventType(str, Enum):
    """Standardized observable agent/workflow event types."""

    CONVERSATION_CREATED = "CONVERSATION_CREATED"
    MESSAGE_RECEIVED = "MESSAGE_RECEIVED"
    STATE_TRANSITION = "STATE_TRANSITION"
    VALIDATION_FAILED = "VALIDATION_FAILED"


class EventStatus(str, Enum):
    """Standardized execution status values for AgentEvent."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


def sanitize_summary(text: str | None) -> str | None:
    """Redact potential sensitive patterns and bound summary length for safe audit logging."""
    if text is None:
        return None
    cleaned = " ".join(text.split())
    for pattern in _SENSITIVE_PATTERNS:
        cleaned = pattern.sub("[REDACTED]", cleaned)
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
