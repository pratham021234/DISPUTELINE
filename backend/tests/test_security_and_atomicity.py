from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.database import create_session_factory
from app.main import create_app
from app.models import AgentEvent, Conversation, DemoAccount, Message
from app.seed.seed_demo_data import seed_demo_data
from app.services.conversation_service import ConversationService
from app.services.conversation_state_machine import ConversationState
from app.services.event_service import EventService, EventType
from app.services.exceptions import DisputeLineError
from app.services.message_service import MessageService


@pytest.fixture()
def secured_client(temp_db_engine: Engine) -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient wired to an isolated seeded test SQLite engine."""
    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as session:
        seed_demo_data(session)

    app = create_app(
        app_settings=Settings(
            app_name="disputeline-api",
            app_env="testing",
            database_url="sqlite:///:memory:",
            frontend_origin="http://localhost:5173",
        ),
        db_engine=temp_db_engine,
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.mark.parametrize(
    ("secret_text", "secret_token"),
    [
        ("My OTP is 482910 for this order.", "482910"),
        ("I entered UPI PIN 7391 and it failed.", "7391"),
        ("My ATM PIN: 9042 stopped working.", "9042"),
        ("Card ending 4321 with CVV 742 was charged.", "742"),
        ("My password is SecretPass99 for netbanking.", "SecretPass99"),
        ("Card 4532123456789012 was debited twice.", "4532123456789012"),
        ("Card 4532 1234 5678 9012 was charged.", "4532 1234 5678 9012"),
        ("Card 4532-1234-5678-9012 failed.", "4532-1234-5678-9012"),
    ],
)
def test_sensitive_credentials_rejected_before_persistence(
    secured_client: TestClient,
    temp_db_engine: Engine,
    secret_text: str,
    secret_token: str,
) -> None:
    session_ref = secured_client.post("/api/v1/conversations").json()["session_reference"]

    response = secured_client.post(
        f"/api/v1/conversations/{session_ref}/messages",
        json={"role": "customer", "content": secret_text},
    )
    assert response.status_code == 422
    payload = response.json()
    assert payload["error"]["code"] == "SENSITIVE_DATA_REJECTED"
    assert secret_token not in response.text

    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as session:
        conv = session.scalar(
            select(Conversation).where(Conversation.session_reference == session_ref)
        )
        assert conv is not None
        assert conv.current_state == ConversationState.GREETING.value
        assert conv.messages == []

        validation_events = [
            ev for ev in conv.agent_events if ev.event_type == "VALIDATION_FAILED"
        ]
        assert len(validation_events) == 1
        assert validation_events[0].error_code == "SENSITIVE_DATA_REJECTED"
        assert secret_token not in (validation_events[0].input_summary or "")
        assert secret_token not in (validation_events[0].output_summary or "")


@pytest.mark.parametrize(
    "ordinary_text",
    [
        "I never received an OTP and still got debited Rs 640.00 on 2026-12-12.",
        "No CVV or PIN was requested for my card ending in 4321.",
        "I forgot my password yesterday after seeing SYN-TXN-1010.",
        "Duplicate charge of 999.00 at BlueWave Telecom on card ending 9012.",
    ],
)
def test_ordinary_dispute_messages_mentioning_keywords_are_allowed(
    secured_client: TestClient,
    ordinary_text: str,
) -> None:
    session_ref = secured_client.post("/api/v1/conversations").json()["session_reference"]

    response = secured_client.post(
        f"/api/v1/conversations/{session_ref}/messages",
        json={"role": "customer", "content": ordinary_text},
    )
    assert response.status_code == 201
    assert response.json()["content"] == ordinary_text


def test_message_atomicity_rolls_back_state_message_and_events_on_db_failure(
    temp_db_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as setup_session:
        seed_demo_data(setup_session)
        conv = ConversationService.create_conversation(setup_session)
        session_ref = conv.session_reference

    original_record = EventService.record_event

    def fail_on_message_received(db, **kwargs):  # type: ignore[no-untyped-def]
        if kwargs.get("event_type") == EventType.MESSAGE_RECEIVED:
            raise OperationalError("INSERT INTO agent_events", {}, Exception("simulated disk error"))
        return original_record(db, **kwargs)

    monkeypatch.setattr(EventService, "record_event", staticmethod(fail_on_message_received))

    with session_factory() as failing_session:
        owned_conv = ConversationService.get_owned_conversation(failing_session, session_ref)
        with pytest.raises(DisputeLineError) as exc_info:
            MessageService.add_customer_message(
                failing_session,
                owned_conv,
                role="customer",
                content="Atomic failure test message",
            )
        assert exc_info.value.code == "MESSAGE_PERSISTENCE_FAILED"

    with session_factory() as verify_session:
        persisted_conv = ConversationService.get_owned_conversation(verify_session, session_ref)
        assert persisted_conv.current_state == ConversationState.GREETING.value
        assert persisted_conv.messages == []
        event_types = [ev.event_type for ev in persisted_conv.agent_events]
        assert event_types == ["CONVERSATION_CREATED"]


def test_conversation_creation_atomicity_leaves_no_orphan_records_on_db_failure(
    temp_db_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as setup_session:
        seed_demo_data(setup_session)

    def fail_on_create_event(db, **kwargs):  # type: ignore[no-untyped-def]
        raise OperationalError("INSERT INTO agent_events", {}, Exception("simulated failure"))

    monkeypatch.setattr(EventService, "record_event", staticmethod(fail_on_create_event))

    with session_factory() as failing_session:
        with pytest.raises(DisputeLineError) as exc_info:
            ConversationService.create_conversation(failing_session)
        assert exc_info.value.code == "CONVERSATION_CREATION_FAILED"

    with session_factory() as verify_session:
        assert verify_session.scalars(select(Conversation)).all() == []
        assert verify_session.scalars(select(AgentEvent)).all() == []


def test_request_validation_and_unhandled_errors_do_not_echo_input_or_sql(
    secured_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_ref = secured_client.post("/api/v1/conversations").json()["session_reference"]

    # Extra fields and non-string content should fail cleanly without echoing raw values.
    bad_resp = secured_client.post(
        f"/api/v1/conversations/{session_ref}/messages",
        json={
            "content": "Valid text",
            "account_id": 999888,
            "current_state": "COMPLETED",
        },
    )
    assert bad_resp.status_code == 422
    assert bad_resp.json()["error"]["code"] == "REQUEST_VALIDATION_FAILED"
    assert "999888" not in bad_resp.text
    assert "COMPLETED" not in bad_resp.text

    # Unhandled internal errors should not leak SQL statements or tracebacks.
    def explode(_db):  # type: ignore[no-untyped-def]
        raise RuntimeError("SELECT * FROM sqlite_master WHERE secret='leak'")

    monkeypatch.setattr(ConversationService, "create_conversation", staticmethod(explode))
    crash_resp = secured_client.post("/api/v1/conversations")
    assert crash_resp.status_code == 500
    assert crash_resp.json() == {
        "error": {
            "code": "INTERNAL_SERVER_ERROR",
            "message": "An unexpected internal error occurred.",
        }
    }


def test_cross_account_modification_and_client_account_override_blocked(
    secured_client: TestClient,
    temp_db_engine: Engine,
) -> None:
    # Client-supplied account_id on conversation creation is ignored; bound to DEMO-ACCT-001.
    created = secured_client.post("/api/v1/conversations", json={"account_id": 999})
    assert created.status_code == 201
    own_ref = created.json()["session_reference"]

    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as session:
        own_conv = session.scalar(
            select(Conversation).where(Conversation.session_reference == own_ref)
        )
        assert own_conv is not None
        assert own_conv.account.account_reference == "DEMO-ACCT-001"

        other_account = DemoAccount(
            account_reference="OTHER-ACCT-777",
            display_name="Isolated User",
            currency="INR",
        )
        session.add(other_account)
        session.flush()
        foreign_conv = Conversation(
            session_reference="sess_foreign_modify_blocked",
            account_id=other_account.id,
            current_state=ConversationState.GREETING.value,
            status="ACTIVE",
        )
        session.add(foreign_conv)
        session.commit()

    # Attempting to modify a foreign account's conversation fails with 404 and leaves it untouched.
    mod_resp = secured_client.post(
        "/api/v1/conversations/sess_foreign_modify_blocked/messages",
        json={"content": "Unauthorized cross-account write"},
    )
    assert mod_resp.status_code == 404
    assert mod_resp.json()["error"]["code"] == "CONVERSATION_NOT_FOUND"

    with session_factory() as verify_session:
        reloaded = verify_session.scalar(
            select(Conversation).where(
                Conversation.session_reference == "sess_foreign_modify_blocked"
            )
        )
        assert reloaded is not None
        assert reloaded.current_state == ConversationState.GREETING.value
        assert verify_session.scalars(
            select(Message).where(Message.conversation_id == reloaded.id)
        ).all() == []
