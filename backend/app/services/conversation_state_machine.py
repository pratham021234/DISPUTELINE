from __future__ import annotations

from enum import Enum

from sqlalchemy.orm import Session

from app.models.base import utc_now
from app.models.conversation import Conversation
from app.services.event_service import EventService, EventStatus, EventType
from app.services.exceptions import InvalidStateTransitionError


class ConversationState(str, Enum):
    """Backend-owned workflow states for DisputeLine dispute intake."""

    GREETING = "GREETING"
    ISSUE_COLLECTION = "ISSUE_COLLECTION"
    TRANSACTION_SEARCH = "TRANSACTION_SEARCH"
    TRANSACTION_SELECTION = "TRANSACTION_SELECTION"
    EXPLANATION_COLLECTION = "EXPLANATION_COLLECTION"
    DRAFT_REVIEW = "DRAFT_REVIEW"
    CONFIRMATION = "CONFIRMATION"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    ERROR = "ERROR"


TERMINAL_STATES: frozenset[ConversationState] = frozenset(
    {
        ConversationState.COMPLETED,
        ConversationState.CANCELLED,
    }
)

# Declarative state transition table. Later milestones activate downstream workflow states
# while preserving the same backend-only transition gate and terminal-state invariants.
ALLOWED_TRANSITIONS: dict[ConversationState, frozenset[ConversationState]] = {
    ConversationState.GREETING: frozenset(
        {
            ConversationState.ISSUE_COLLECTION,
            ConversationState.CANCELLED,
            ConversationState.ERROR,
        }
    ),
    ConversationState.ISSUE_COLLECTION: frozenset(
        {
            ConversationState.TRANSACTION_SEARCH,
            ConversationState.CANCELLED,
            ConversationState.ERROR,
        }
    ),
    ConversationState.TRANSACTION_SEARCH: frozenset(
        {
            ConversationState.TRANSACTION_SELECTION,
            ConversationState.ISSUE_COLLECTION,
            ConversationState.CANCELLED,
            ConversationState.ERROR,
        }
    ),
    ConversationState.TRANSACTION_SELECTION: frozenset(
        {
            ConversationState.EXPLANATION_COLLECTION,
            ConversationState.ISSUE_COLLECTION,
            ConversationState.TRANSACTION_SEARCH,
            ConversationState.CANCELLED,
            ConversationState.ERROR,
        }
    ),
    ConversationState.EXPLANATION_COLLECTION: frozenset(
        {
            ConversationState.DRAFT_REVIEW,
            ConversationState.CANCELLED,
            ConversationState.ERROR,
        }
    ),
    ConversationState.DRAFT_REVIEW: frozenset(
        {
            ConversationState.CONFIRMATION,
            ConversationState.EXPLANATION_COLLECTION,
            ConversationState.CANCELLED,
            ConversationState.ERROR,
        }
    ),
    ConversationState.CONFIRMATION: frozenset(
        {
            ConversationState.COMPLETED,
            ConversationState.DRAFT_REVIEW,
            ConversationState.CANCELLED,
            ConversationState.ERROR,
        }
    ),
    ConversationState.ERROR: frozenset(
        {
            ConversationState.ISSUE_COLLECTION,
            ConversationState.CANCELLED,
        }
    ),
    ConversationState.COMPLETED: frozenset(),
    ConversationState.CANCELLED: frozenset(),
}


class ConversationStateMachine:
    """Deterministic backend validator and executor for conversation state transitions."""

    @staticmethod
    def parse_state(raw_state: str) -> ConversationState:
        """Convert a persisted or requested state string into a validated ConversationState."""
        try:
            return ConversationState(raw_state)
        except ValueError as exc:
            raise InvalidStateTransitionError(
                from_state=raw_state,
                to_state=raw_state,
                reason=f"Unknown conversation state '{raw_state}'.",
            ) from exc

    @staticmethod
    def can_transition(from_state: ConversationState, to_state: ConversationState) -> bool:
        """Return True iff the transition is explicitly permitted by ALLOWED_TRANSITIONS."""
        if from_state in TERMINAL_STATES:
            return False
        return to_state in ALLOWED_TRANSITIONS.get(from_state, frozenset())

    @classmethod
    def transition(
        cls,
        db: Session,
        conversation: Conversation,
        target_state: ConversationState | str,
        *,
        reason: str,
        commit_on_failure: bool = True,
    ) -> ConversationState:
        """Validate and apply a state transition, recording an observable AgentEvent."""
        previous_state_raw = conversation.current_state
        try:
            current = cls.parse_state(previous_state_raw)
        except InvalidStateTransitionError:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"from={previous_state_raw}, to={target_state}",
                output_summary="Invalid current conversation state",
                error_code="INVALID_STATE_TRANSITION",
            )
            if commit_on_failure:
                db.commit()
            raise

        try:
            target = (
                target_state
                if isinstance(target_state, ConversationState)
                else cls.parse_state(target_state)
            )
        except InvalidStateTransitionError:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"from={current.value}, to={target_state}",
                output_summary=f"Rejected unknown target state '{target_state}'",
                error_code="INVALID_STATE_TRANSITION",
            )
            if commit_on_failure:
                db.commit()
            raise

        if current in TERMINAL_STATES:
            failure_reason = (
                f"Cannot transition from terminal state '{current.value}' to '{target.value}'."
            )
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"from={current.value}, to={target.value}",
                output_summary=failure_reason,
                error_code="INVALID_STATE_TRANSITION",
            )
            if commit_on_failure:
                db.commit()
            raise InvalidStateTransitionError(current.value, target.value, failure_reason)

        if not cls.can_transition(current, target):
            failure_reason = (
                f"Transition from '{current.value}' to '{target.value}' is not permitted."
            )
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"from={current.value}, to={target.value}",
                output_summary=failure_reason,
                error_code="INVALID_STATE_TRANSITION",
            )
            if commit_on_failure:
                db.commit()
            raise InvalidStateTransitionError(current.value, target.value, failure_reason)

        conversation.current_state = target.value
        conversation.updated_at = utc_now()
        if target in TERMINAL_STATES:
            conversation.status = target.value

        EventService.record_event(
            db,
            conversation_id=conversation.id,
            event_type=EventType.STATE_TRANSITION,
            event_status=EventStatus.SUCCESS,
            input_summary=f"from={current.value}, to={target.value}",
            output_summary=f"{current.value} -> {target.value}: {reason}",
        )
        return target
