from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import (
    check_database_connection,
    create_db_engine,
    create_session_factory,
    init_db,
)
from app.models import (
    AgentEvent,
    Conversation,
    DemoAccount,
    DisputeCase,
    DisputeDraft,
    Message,
    Transaction,
)


def test_database_connection_and_table_initialization(temp_db_engine: Engine) -> None:
    ok, error = check_database_connection(temp_db_engine)
    assert ok is True
    assert error is None

    inspector = inspect(temp_db_engine)
    tables = set(inspector.get_table_names())
    assert {
        "demo_accounts",
        "transactions",
        "conversations",
        "messages",
        "agent_events",
        "dispute_drafts",
        "dispute_cases",
    }.issubset(tables)


def test_init_db_is_repeatable_and_non_destructive(tmp_path: Path) -> None:
    db_file = tmp_path / "nested" / "repeatable.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        init_db(engine)
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            account = DemoAccount(
                account_reference="ACCT-KEEP-001",
                display_name="Preserved User",
                currency="INR",
            )
            session.add(account)
            session.commit()

        # Calling init_db again must not wipe existing data.
        init_db(engine)
        with session_factory() as session:
            persisted = session.scalar(
                select(DemoAccount).where(DemoAccount.account_reference == "ACCT-KEEP-001")
            )
            assert persisted is not None
            assert persisted.display_name == "Preserved User"
    finally:
        engine.dispose()


def test_decimal_amount_and_utc_timestamp_persistence(db_session: Session) -> None:
    account = DemoAccount(
        account_reference="ACCT-DEC-001",
        display_name="Decimal Tester",
        currency="INR",
    )
    db_session.add(account)
    db_session.flush()

    tx_time = datetime(2026, 12, 10, 14, 30, tzinfo=timezone.utc)
    tx = Transaction(
        account_id=account.id,
        transaction_reference="TXN-DEC-001",
        merchant="Precision Store",
        amount=Decimal("1249.50"),
        currency="INR",
        payment_method="CARD",
        transaction_date=tx_time,
        description="Decimal precision check",
        status="COMPLETED",
    )
    db_session.add(tx)
    db_session.commit()

    db_session.expire_all()
    loaded = db_session.scalar(select(Transaction).where(Transaction.transaction_reference == "TXN-DEC-001"))
    assert loaded is not None
    assert isinstance(loaded.amount, Decimal)
    assert loaded.amount == Decimal("1249.50")
    assert loaded.transaction_date.tzinfo == timezone.utc
    assert loaded.created_at.tzinfo == timezone.utc


def test_model_relationships_and_cascades(db_session: Session) -> None:
    account = DemoAccount(
        account_reference="ACCT-REL-001",
        display_name="Relation Tester",
        currency="INR",
    )
    db_session.add(account)
    db_session.flush()

    tx = Transaction(
        account_id=account.id,
        transaction_reference="TXN-REL-001",
        merchant="Test Merchant",
        amount=Decimal("500.00"),
        currency="INR",
        payment_method="UPI",
        transaction_date=datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc),
        description="Relationship check",
        status="COMPLETED",
    )
    db_session.add(tx)
    db_session.flush()

    conversation = Conversation(
        session_reference="SESS-REL-001",
        account_id=account.id,
        current_state="DRAFT_READY",
        status="ACTIVE",
    )
    db_session.add(conversation)
    db_session.flush()

    message = Message(
        conversation_id=conversation.id,
        role="customer",
        content="I was charged twice.",
    )
    event = AgentEvent(
        conversation_id=conversation.id,
        event_type="customer_message",
        event_status="SUCCESS",
        input_summary="Message received",
        output_summary="Persisted",
        duration_ms=4,
    )
    draft = DisputeDraft(
        conversation_id=conversation.id,
        transaction_id=tx.id,
        issue_category="DUPLICATE_CHARGE",
        explanation="Duplicate debit at checkout",
        draft_version=1,
        status="DRAFT",
    )
    case = DisputeCase(
        conversation_id=conversation.id,
        transaction_id=tx.id,
        case_reference="CASE-REL-001",
        issue_category="DUPLICATE_CHARGE",
        explanation="Duplicate debit at checkout",
        status="OPEN",
    )
    db_session.add_all([message, event, draft, case])
    db_session.commit()

    db_session.expire_all()
    loaded_conv = db_session.scalar(
        select(Conversation).where(Conversation.session_reference == "SESS-REL-001")
    )
    assert loaded_conv is not None
    assert loaded_conv.account.account_reference == "ACCT-REL-001"
    assert len(loaded_conv.messages) == 1
    assert len(loaded_conv.agent_events) == 1
    assert len(loaded_conv.dispute_drafts) == 1
    assert len(loaded_conv.dispute_cases) == 1
    assert loaded_conv.dispute_cases[0].transaction.transaction_reference == "TXN-REL-001"

    # Deleting conversation cascades to messages, agent_events, drafts, and cases.
    db_session.delete(loaded_conv)
    db_session.commit()
    assert db_session.scalars(select(Message)).all() == []
    assert db_session.scalars(select(AgentEvent)).all() == []
    assert db_session.scalars(select(DisputeDraft)).all() == []
    assert db_session.scalars(select(DisputeCase)).all() == []


def test_unique_and_check_constraints_enforced(db_session: Session) -> None:
    account = DemoAccount(
        account_reference="ACCT-UNQ-001",
        display_name="Unique Tester",
        currency="INR",
    )
    db_session.add(account)
    db_session.commit()

    # Duplicate account_reference rejected
    db_session.add(
        DemoAccount(
            account_reference="ACCT-UNQ-001",
            display_name="Duplicate Account",
            currency="INR",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # Non-positive amount rejected by check constraint
    db_session.add(
        Transaction(
            account_id=account.id,
            transaction_reference="TXN-BAD-AMT",
            merchant="Bad Amount",
            amount=Decimal("0.00"),
            currency="INR",
            payment_method="UPI",
            transaction_date=datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc),
            description="Invalid zero amount",
            status="COMPLETED",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    tx = Transaction(
        account_id=account.id,
        transaction_reference="TXN-UNQ-001",
        merchant="Valid Merchant",
        amount=Decimal("100.00"),
        currency="INR",
        payment_method="UPI",
        transaction_date=datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc),
        description="Valid transaction",
        status="COMPLETED",
    )
    conv = Conversation(
        session_reference="SESS-UNQ-001",
        account_id=account.id,
    )
    db_session.add_all([tx, conv])
    db_session.commit()

    # Duplicate case_reference rejected
    db_session.add(
        DisputeCase(
            conversation_id=conv.id,
            transaction_id=tx.id,
            case_reference="CASE-DUP-001",
            issue_category="UNAUTHORIZED",
            explanation="First case",
        )
    )
    db_session.commit()

    db_session.add(
        DisputeCase(
            conversation_id=conv.id,
            transaction_id=tx.id,
            case_reference="CASE-DUP-001",
            issue_category="UNAUTHORIZED",
            explanation="Duplicate case ref",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # Duplicate (conversation_id, draft_version) rejected
    db_session.add(
        DisputeDraft(
            conversation_id=conv.id,
            transaction_id=tx.id,
            issue_category="UNAUTHORIZED",
            explanation="Version 1",
            draft_version=1,
        )
    )
    db_session.commit()

    db_session.add(
        DisputeDraft(
            conversation_id=conv.id,
            transaction_id=tx.id,
            issue_category="UNAUTHORIZED",
            explanation="Duplicate version 1",
            draft_version=1,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
