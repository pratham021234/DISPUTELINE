from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AgentEvent, Conversation, DemoAccount
from app.services.conversation_state_machine import (
    ALLOWED_TRANSITIONS,
    TERMINAL_STATES,
    ConversationState,
    ConversationStateMachine,
)
from app.services.exceptions import InvalidStateTransitionError


def _create_conversation(db_session: Session, state: ConversationState) -> Conversation:
    account = DemoAccount(
        account_reference="DEMO-ACCT-001",
        display_name="State Tester",
        currency="INR",
    )
    db_session.add(account)
    db_session.flush()

    conversation = Conversation(
        session_reference=f"sess_sm_{state.value.lower()}",
        account_id=account.id,
        current_state=state.value,
        status="ACTIVE",
    )
    db_session.add(conversation)
    db_session.commit()
    db_session.refresh(conversation)
    return conversation


def test_valid_state_transition_persists_state_and_records_event(db_session: Session) -> None:
    conversation = _create_conversation(db_session, ConversationState.GREETING)
    previous_updated_at = conversation.updated_at

    new_state = ConversationStateMachine.transition(
        db_session,
        conversation,
        ConversationState.ISSUE_COLLECTION,
        reason="Customer described initial payment concern",
    )
    db_session.commit()
    db_session.refresh(conversation)

    assert new_state == ConversationState.ISSUE_COLLECTION
    assert conversation.current_state == ConversationState.ISSUE_COLLECTION.value
    assert conversation.updated_at >= previous_updated_at

    events = db_session.scalars(
        select(AgentEvent).where(AgentEvent.conversation_id == conversation.id)
    ).all()
    assert len(events) == 1
    assert events[0].event_type == "STATE_TRANSITION"
    assert events[0].event_status == "SUCCESS"
    assert "from=GREETING" in (events[0].input_summary or "")
    assert "to=ISSUE_COLLECTION" in (events[0].input_summary or "")
    assert "GREETING -> ISSUE_COLLECTION" in (events[0].output_summary or "")


def test_invalid_transition_rejected_and_records_validation_failed(db_session: Session) -> None:
    conversation = _create_conversation(db_session, ConversationState.GREETING)

    with pytest.raises(InvalidStateTransitionError) as exc_info:
        ConversationStateMachine.transition(
            db_session,
            conversation,
            ConversationState.COMPLETED,
            reason="Attempted skip directly to completion",
        )

    assert exc_info.value.code == "INVALID_STATE_TRANSITION"
    assert exc_info.value.status_code == 409

    db_session.refresh(conversation)
    assert conversation.current_state == ConversationState.GREETING.value

    events = db_session.scalars(
        select(AgentEvent).where(AgentEvent.conversation_id == conversation.id)
    ).all()
    assert len(events) == 1
    assert events[0].event_type == "VALIDATION_FAILED"
    assert events[0].event_status == "FAILED"
    assert events[0].error_code == "INVALID_STATE_TRANSITION"


@pytest.mark.parametrize("terminal_state", sorted(TERMINAL_STATES, key=lambda s: s.value))
def test_terminal_states_cannot_transition_to_any_state(
    db_session: Session,
    terminal_state: ConversationState,
) -> None:
    conversation = _create_conversation(db_session, terminal_state)
    assert ALLOWED_TRANSITIONS[terminal_state] == frozenset()

    for target in ConversationState:
        assert ConversationStateMachine.can_transition(terminal_state, target) is False
        with pytest.raises(InvalidStateTransitionError):
            ConversationStateMachine.transition(
                db_session,
                conversation,
                target,
                reason="Invalid terminal exit attempt",
            )

    db_session.refresh(conversation)
    assert conversation.current_state == terminal_state.value

    failed_events = db_session.scalars(
        select(AgentEvent).where(
            AgentEvent.conversation_id == conversation.id,
            AgentEvent.event_type == "VALIDATION_FAILED",
        )
    ).all()
    assert len(failed_events) == len(list(ConversationState))
