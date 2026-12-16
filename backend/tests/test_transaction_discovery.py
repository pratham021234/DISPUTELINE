from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.database import create_session_factory
from app.main import create_app
from app.models import (
    AgentEvent,
    Conversation,
    DemoAccount,
    Transaction,
    TransactionCandidate,
)
from app.schemas.transaction_search import TransactionSearchRequest
from app.seed.seed_demo_data import seed_demo_data
from app.services.conversation_service import ConversationService
from app.services.conversation_state_machine import (
    ConversationState,
    ConversationStateMachine,
)
from app.services.event_service import EventService, EventType
from app.services.exceptions import DisputeLineError
from app.services.transaction_search_service import TransactionSearchService


@pytest.fixture()
def tx_client(temp_db_engine: Engine) -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient wired to an isolated seeded test database."""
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
    with TestClient(app) as client:
        yield client


def _start_issue_collection(client: TestClient, message: str = "I have a payment issue.") -> str:
    conv = client.post("/api/v1/conversations")
    assert conv.status_code == 201
    session_ref = conv.json()["session_reference"]
    msg = client.post(
        f"/api/v1/conversations/{session_ref}/messages",
        json={"role": "customer", "content": message},
    )
    assert msg.status_code == 201
    return session_ref


def test_exact_merchant_and_amount_match(tx_client: TestClient) -> None:
    session_ref = _start_issue_collection(tx_client)

    resp = tx_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/search",
        json={"merchant": "FreshBasket Mart", "amount": "499.00"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["current_state"] == "TRANSACTION_SELECTION"
    assert data["search_reference"].startswith("srch_")
    assert data["candidate_count"] >= 1
    top = data["candidates"][0]
    assert top["transaction_reference"] == "SYN-TXN-1001"
    assert top["merchant"] == "FreshBasket Mart"
    assert Decimal(str(top["amount"])) == Decimal("499.00")
    assert Decimal(str(top["match_score"])) == Decimal("100.00")
    assert "Exact merchant match." in top["match_reasons"]
    assert "Amount matches exactly." in top["match_reasons"]
    assert "account_id" not in top


def test_partial_case_insensitive_and_fuzzy_merchant_matching(tx_client: TestClient) -> None:
    # Partial + case-insensitive
    s1 = _start_issue_collection(tx_client)
    r1 = tx_client.post(
        f"/api/v1/conversations/{s1}/transactions/search",
        json={"merchant": "freshbasket"},
    )
    assert r1.status_code == 200
    refs1 = {c["transaction_reference"] for c in r1.json()["candidates"]}
    assert {"SYN-TXN-1001", "SYN-TXN-1002", "SYN-TXN-1019"}.issubset(refs1)

    # Minor spelling difference
    s2 = _start_issue_collection(tx_client)
    r2 = tx_client.post(
        f"/api/v1/conversations/{s2}/transactions/search",
        json={"merchant": "FreshBaskt Mart"},
    )
    assert r2.status_code == 200
    assert r2.json()["candidate_count"] >= 2
    # Both "FreshBasket Mart" records tie on top score; most recent date (SYN-TXN-1019) ranks #1.
    assert r2.json()["candidates"][0]["transaction_reference"] == "SYN-TXN-1019"
    assert r2.json()["candidates"][0]["merchant"] == "FreshBasket Mart"
    assert any("Similar merchant name" in reason for reason in r2.json()["candidates"][0]["match_reasons"])


def test_approximate_amount_nearby_date_payment_method_and_description_signals(
    tx_client: TestClient,
) -> None:
    # Approximate amount: 2000.00 matches 1987.45 (SYN-TXN-1008) cleanly
    s1 = _start_issue_collection(tx_client)
    r1 = tx_client.post(
        f"/api/v1/conversations/{s1}/transactions/search",
        json={"amount": "2000.00"},
    )
    assert r1.status_code == 200
    top1 = r1.json()["candidates"][0]
    assert top1["transaction_reference"] == "SYN-TXN-1008"
    assert any("Approximate amount match" in reason for reason in top1["match_reasons"])

    # Nearby date (1 day off) + description supporting signal
    s2 = _start_issue_collection(tx_client)
    r2 = tx_client.post(
        f"/api/v1/conversations/{s2}/transactions/search",
        json={
            "merchant": "MetroLink Transit",
            "transaction_date": "2026-12-07",
            "payment_method": "upi",
            "description": "smartcard recharge",
        },
    )
    assert r2.status_code == 200
    top2 = r2.json()["candidates"][0]
    assert top2["transaction_reference"] == "SYN-TXN-1007"
    assert any("1 day before" in reason for reason in top2["match_reasons"])
    assert any("Payment method matches (UPI)" in reason for reason in top2["match_reasons"])
    assert any("description" in reason.lower() for reason in top2["match_reasons"])

    # Payment method conflict penalizes score with clear reason
    s3 = _start_issue_collection(tx_client)
    r3 = tx_client.post(
        f"/api/v1/conversations/{s3}/transactions/search",
        json={"merchant": "MetroLink Transit", "payment_method": "CARD"},
    )
    assert r3.status_code == 200
    top3 = r3.json()["candidates"][0]
    assert Decimal(str(top3["match_score"])) < Decimal(str(top2["match_score"]))
    assert any("Payment method differs" in reason for reason in top3["match_reasons"])


def test_multiple_plausible_candidates_and_deterministic_tie_breaking(
    tx_client: TestClient,
) -> None:
    session_ref = _start_issue_collection(tx_client)

    resp = tx_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/search",
        json={"merchant": "UrbanBite Kitchen", "amount": "640.00"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["current_state"] == "TRANSACTION_SELECTION"
    assert data["candidate_count"] == 2
    # Most recent transaction_date first (13:13 SYN-TXN-1017 before 13:10 SYN-TXN-1016)
    assert [c["transaction_reference"] for c in data["candidates"]] == [
        "SYN-TXN-1017",
        "SYN-TXN-1016",
    ]


def test_no_matching_candidates_keeps_conversation_searchable_and_logs_empty_event(
    tx_client: TestClient,
    temp_db_engine: Engine,
) -> None:
    session_ref = _start_issue_collection(tx_client)

    resp = tx_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/search",
        json={"merchant": "ZetaSpace Airlines", "amount": "99999.00"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["candidate_count"] == 0
    assert data["candidates"] == []
    assert data["current_state"] == "ISSUE_COLLECTION"

    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as session:
        conv = ConversationService.get_owned_conversation(session, session_ref)
        event_types = [ev.event_type for ev in conv.agent_events]
        assert "TRANSACTION_SEARCH_STARTED" in event_types
        assert "TRANSACTION_SEARCH_EMPTY" in event_types

    # Subsequent refined search works seamlessly from ISSUE_COLLECTION.
    retry = tx_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/search",
        json={"merchant": "Horizon Bookshop"},
    )
    assert retry.status_code == 200
    assert retry.json()["candidate_count"] == 1
    assert retry.json()["current_state"] == "TRANSACTION_SELECTION"


@pytest.mark.parametrize(
    "bad_payload",
    [
        {},
        {"merchant": "   "},
        {"description": "\t\n"},
        {"amount": "0"},
        {"amount": "-15.00"},
        {"amount": "12.345"},
        {"amount": "not-a-number"},
        {"transaction_date": "2026-99-99"},
        {"transaction_date": "1990-01-01"},
        {"payment_method": "CRYPTO"},
        {"merchant": "My OTP is 482910"},
    ],
)
def test_invalid_search_criteria_rejected(tx_client: TestClient, bad_payload: dict[str, object]) -> None:
    session_ref = _start_issue_collection(tx_client)
    resp = tx_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/search",
        json=bad_payload,
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "REQUEST_VALIDATION_FAILED"


def test_max_candidate_limit_respected(temp_db_engine: Engine) -> None:
    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as session:
        seed_demo_data(session)

    app = create_app(
        app_settings=Settings(
            app_name="disputeline-api",
            app_env="testing",
            transaction_max_candidates=2,
        ),
        db_engine=temp_db_engine,
    )
    with TestClient(app) as client:
        session_ref = _start_issue_collection(client)
        resp = client.post(
            f"/api/v1/conversations/{session_ref}/transactions/search",
            json={"merchant": "FreshBasket"},
        )
        assert resp.status_code == 200
        assert resp.json()["candidate_count"] == 2


def test_cross_account_isolation_and_cross_session_candidate_protection(
    tx_client: TestClient,
    temp_db_engine: Engine,
) -> None:
    # Seed a separate account with an exact-matching transaction that must NEVER appear.
    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as session:
        other_account = DemoAccount(
            account_reference="OTHER-ACCT-002",
            display_name="Separate Customer",
            currency="INR",
        )
        session.add(other_account)
        session.flush()
        session.add(
            Transaction(
                account_id=other_account.id,
                transaction_reference="OTHER-TXN-9999",
                merchant="FreshBasket Mart",
                amount=Decimal("499.00"),
                currency="INR",
                payment_method="UPI",
                transaction_date=datetime(2026, 12, 1, 9, 15, tzinfo=timezone.utc),
                description="Foreign account transaction",
                status="COMPLETED",
            )
        )
        session.commit()

    sess_a = _start_issue_collection(tx_client)
    sess_b = _start_issue_collection(tx_client)

    search_a = tx_client.post(
        f"/api/v1/conversations/{sess_a}/transactions/search",
        json={"merchant": "FreshBasket Mart", "amount": "499.00"},
    ).json()
    refs_a = [c["transaction_reference"] for c in search_a["candidates"]]
    assert "OTHER-TXN-9999" not in refs_a
    assert "SYN-TXN-1001" in refs_a

    # Session B enters TRANSACTION_SELECTION with its own batch, then tries Session A's candidate.
    tx_client.post(
        f"/api/v1/conversations/{sess_b}/transactions/search",
        json={"merchant": "Horizon Bookshop"},
    )
    cand_a = search_a["candidates"][0]["candidate_id"]
    cross_select = tx_client.post(
        f"/api/v1/conversations/{sess_b}/transactions/select",
        json={
            "search_reference": search_a["search_reference"],
            "candidate_id": cand_a,
        },
    )
    assert cross_select.status_code == 404
    assert cross_select.json()["error"]["code"] == "CANDIDATE_NOT_FOUND"

    # Unknown session search returns 404.
    unknown = tx_client.post(
        "/api/v1/conversations/sess_missing_999/transactions/search",
        json={"merchant": "FreshBasket Mart"},
    )
    assert unknown.status_code == 404


def test_selection_validates_batch_state_and_persists_atomically(
    tx_client: TestClient,
    temp_db_engine: Engine,
) -> None:
    session_ref = _start_issue_collection(tx_client)

    # First search batch (stale once second search runs)
    batch_1 = tx_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/search",
        json={"merchant": "FreshBasket Mart"},
    ).json()

    # Second search batch supersedes batch 1
    batch_2 = tx_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/search",
        json={"merchant": "UrbanBite Kitchen", "amount": "640.00"},
    ).json()
    assert batch_2["candidate_count"] == 2

    # Selecting candidate from stale batch 1 is rejected without changing state.
    stale_resp = tx_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/select",
        json={
            "search_reference": batch_1["search_reference"],
            "candidate_id": batch_1["candidates"][0]["candidate_id"],
        },
    )
    assert stale_resp.status_code == 409
    assert stale_resp.json()["error"]["code"] == "STALE_SEARCH_BATCH"

    # Selecting raw Transaction.id instead of offered candidate_id fails if not a matching candidate.
    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as session:
        unrelated_tx = session.scalar(
            select(Transaction).where(Transaction.transaction_reference == "SYN-TXN-1024")
        )
        assert unrelated_tx is not None
        raw_tx_id = unrelated_tx.id

    forged_resp = tx_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/select",
        json={
            "search_reference": batch_2["search_reference"],
            "candidate_id": raw_tx_id,
        },
    )
    assert forged_resp.status_code in {404, 409}

    # Valid selection from active batch 2
    chosen = batch_2["candidates"][0]
    select_resp = tx_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/select",
        json={
            "search_reference": batch_2["search_reference"],
            "candidate_id": chosen["candidate_id"],
        },
    )
    assert select_resp.status_code == 200
    selected_data = select_resp.json()
    assert selected_data["current_state"] == "EXPLANATION_COLLECTION"
    assert selected_data["selected_candidate_id"] == chosen["candidate_id"]
    assert selected_data["transaction"]["transaction_reference"] == chosen["transaction_reference"]

    # Re-selecting in EXPLANATION_COLLECTION is rejected.
    repeat_resp = tx_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/select",
        json={
            "search_reference": batch_2["search_reference"],
            "candidate_id": batch_2["candidates"][1]["candidate_id"],
        },
    )
    assert repeat_resp.status_code == 409
    assert repeat_resp.json()["error"]["code"] == "INVALID_STATE_FOR_SELECTION"

    # Verify DB persistence in a fresh session.
    with session_factory() as verify_session:
        conv = ConversationService.get_owned_conversation(verify_session, session_ref)
        assert conv.current_state == "EXPLANATION_COLLECTION"

        batch_2_rows = verify_session.scalars(
            select(TransactionCandidate).where(
                TransactionCandidate.conversation_id == conv.id,
                TransactionCandidate.search_reference == batch_2["search_reference"],
            )
        ).all()
        statuses = {row.id: row.status for row in batch_2_rows}
        assert statuses[chosen["candidate_id"]] == "SELECTED"
        assert statuses[batch_2["candidates"][1]["candidate_id"]] == "NOT_SELECTED"

        selected_row = next(row for row in batch_2_rows if row.id == chosen["candidate_id"])
        assert selected_row.selected_at is not None

        event_types = [ev.event_type for ev in conv.agent_events]
        assert "TRANSACTION_SELECTED" in event_types


def test_invalid_states_and_terminal_conversation_reject_search_and_select(
    tx_client: TestClient,
    temp_db_engine: Engine,
) -> None:
    # Cannot search directly from GREETING before customer message.
    greeting_ref = tx_client.post("/api/v1/conversations").json()["session_reference"]
    bad_search = tx_client.post(
        f"/api/v1/conversations/{greeting_ref}/transactions/search",
        json={"merchant": "FreshBasket"},
    )
    assert bad_search.status_code == 409
    assert bad_search.json()["error"]["code"] == "INVALID_STATE_TRANSITION"

    # Cannot select while in ISSUE_COLLECTION.
    issue_ref = _start_issue_collection(tx_client)
    bad_select = tx_client.post(
        f"/api/v1/conversations/{issue_ref}/transactions/select",
        json={"search_reference": "srch_fake", "candidate_id": 1},
    )
    assert bad_select.status_code == 409
    assert bad_select.json()["error"]["code"] == "INVALID_STATE_FOR_SELECTION"

    # Terminal CANCELLED conversation rejects search and select.
    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as session:
        conv = ConversationService.get_owned_conversation(session, issue_ref)
        conv.current_state = ConversationState.CANCELLED.value
        conv.status = ConversationState.CANCELLED.value
        session.commit()

    term_search = tx_client.post(
        f"/api/v1/conversations/{issue_ref}/transactions/search",
        json={"merchant": "FreshBasket"},
    )
    term_select = tx_client.post(
        f"/api/v1/conversations/{issue_ref}/transactions/select",
        json={"search_reference": "srch_fake", "candidate_id": 1},
    )
    assert term_search.status_code == 409
    assert term_search.json()["error"]["code"] == "CONVERSATION_TERMINAL_STATE"
    assert term_select.status_code == 409
    assert term_select.json()["error"]["code"] == "CONVERSATION_TERMINAL_STATE"


def test_atomicity_failure_during_candidate_persistence_and_search_events_and_transitions(
    temp_db_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as setup_session:
        seed_demo_data(setup_session)
        conv = ConversationService.create_conversation(setup_session)
        ConversationStateMachine.transition(
            setup_session,
            conv,
            ConversationState.ISSUE_COLLECTION,
            reason="Test setup",
        )
        setup_session.commit()
        session_ref = conv.session_reference

    criteria = TransactionSearchRequest(merchant="FreshBasket Mart", amount=Decimal("499.00"))

    # 1. Failure during candidate persistence (flush raises OperationalError)
    with session_factory() as s1:
        owned = ConversationService.get_owned_conversation(s1, session_ref)
        monkeypatch.setattr(
            s1,
            "flush",
            lambda: (_ for _ in ()).throw(OperationalError("INSERT", {}, Exception("disk full"))),
        )
        with pytest.raises(DisputeLineError) as exc1:
            TransactionSearchService.search_transactions(s1, owned, criteria)
        assert exc1.value.code == "TRANSACTION_SEARCH_FAILED"

    # 2. Failure during event creation (TRANSACTION_SEARCH_COMPLETED)
    original_record = EventService.record_event

    def fail_search_completed(db, **kwargs):  # type: ignore[no-untyped-def]
        if kwargs.get("event_type") == EventType.TRANSACTION_SEARCH_COMPLETED:
            raise OperationalError("INSERT", {}, Exception("event failure"))
        return original_record(db, **kwargs)

    monkeypatch.setattr(EventService, "record_event", staticmethod(fail_search_completed))
    with session_factory() as s2:
        owned = ConversationService.get_owned_conversation(s2, session_ref)
        with pytest.raises(DisputeLineError) as exc2:
            TransactionSearchService.search_transactions(s2, owned, criteria)
        assert exc2.value.code == "TRANSACTION_SEARCH_FAILED"

    # 3. Failure during state transition to TRANSACTION_SELECTION
    monkeypatch.undo()
    original_transition = ConversationStateMachine.transition

    def fail_selection_transition(db, conversation, target_state, *, reason):  # type: ignore[no-untyped-def]
        if target_state == ConversationState.TRANSACTION_SELECTION:
            raise OperationalError("UPDATE", {}, Exception("transition failure"))
        return original_transition(db, conversation, target_state, reason=reason)

    monkeypatch.setattr(
        ConversationStateMachine,
        "transition",
        classmethod(lambda _cls, db, conv, target, *, reason: fail_selection_transition(db, conv, target, reason=reason)),
    )
    with session_factory() as s3:
        owned = ConversationService.get_owned_conversation(s3, session_ref)
        with pytest.raises(DisputeLineError) as exc3:
            TransactionSearchService.search_transactions(s3, owned, criteria)
        assert exc3.value.code == "TRANSACTION_SEARCH_FAILED"

    # Verify ZERO partial candidates, ZERO state changes, and ZERO search events survived.
    with session_factory() as verify:
        persisted_conv = ConversationService.get_owned_conversation(verify, session_ref)
        assert persisted_conv.current_state == ConversationState.ISSUE_COLLECTION.value
        assert verify.scalars(select(TransactionCandidate)).all() == []
        event_types = [ev.event_type for ev in persisted_conv.agent_events]
        assert event_types == ["CONVERSATION_CREATED", "STATE_TRANSITION"]


def test_atomicity_failure_during_selection_event_and_transition(
    temp_db_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as setup_session:
        seed_demo_data(setup_session)
        conv = ConversationService.create_conversation(setup_session)
        ConversationStateMachine.transition(
            setup_session,
            conv,
            ConversationState.ISSUE_COLLECTION,
            reason="Test setup",
        )
        setup_session.commit()
        search_ref, cands = TransactionSearchService.search_transactions(
            setup_session,
            conv,
            TransactionSearchRequest(merchant="UrbanBite Kitchen", amount=Decimal("640.00")),
        )
        assert len(cands) == 2
        session_ref = conv.session_reference
        cand_id = cands[0].id

    # 1. Failure during TRANSACTION_SELECTED event creation
    original_record = EventService.record_event

    def fail_selected_event(db, **kwargs):  # type: ignore[no-untyped-def]
        if kwargs.get("event_type") == EventType.TRANSACTION_SELECTED:
            raise OperationalError("INSERT", {}, Exception("event failure"))
        return original_record(db, **kwargs)

    monkeypatch.setattr(EventService, "record_event", staticmethod(fail_selected_event))
    with session_factory() as s1:
        owned = ConversationService.get_owned_conversation(s1, session_ref)
        with pytest.raises(DisputeLineError) as exc1:
            TransactionSearchService.select_candidate(
                s1,
                owned,
                search_reference=search_ref,
                candidate_id=cand_id,
            )
        assert exc1.value.code == "CANDIDATE_SELECTION_FAILED"

    # 2. Failure during state transition to EXPLANATION_COLLECTION
    monkeypatch.undo()
    monkeypatch.setattr(
        ConversationStateMachine,
        "transition",
        classmethod(
            lambda _cls, *_args, **_kwargs: (_ for _ in ()).throw(
                OperationalError("UPDATE", {}, Exception("transition failure"))
            )
        ),
    )
    with session_factory() as s2:
        owned = ConversationService.get_owned_conversation(s2, session_ref)
        with pytest.raises(DisputeLineError) as exc2:
            TransactionSearchService.select_candidate(
                s2,
                owned,
                search_reference=search_ref,
                candidate_id=cand_id,
            )
        assert exc2.value.code == "CANDIDATE_SELECTION_FAILED"

    # 3. Failure during selection batch update
    monkeypatch.undo()
    with session_factory() as s3:
        owned = ConversationService.get_owned_conversation(s3, session_ref)
        monkeypatch.setattr(
            s3,
            "execute",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                OperationalError("UPDATE", {}, Exception("selection update failure"))
            ),
        )
        with pytest.raises(DisputeLineError) as exc3:
            TransactionSearchService.select_candidate(
                s3,
                owned,
                search_reference=search_ref,
                candidate_id=cand_id,
            )
        assert exc3.value.code == "CANDIDATE_SELECTION_FAILED"

    # Verify candidates remain CANDIDATE, selected_at is None, state remains TRANSACTION_SELECTION.
    with session_factory() as verify:
        persisted_conv = ConversationService.get_owned_conversation(verify, session_ref)
        assert persisted_conv.current_state == ConversationState.TRANSACTION_SELECTION.value
        cands_after = verify.scalars(
            select(TransactionCandidate).where(TransactionCandidate.conversation_id == persisted_conv.id)
        ).all()
        assert all(c.status == "CANDIDATE" and c.selected_at is None for c in cands_after)
        assert all(ev.event_type != "TRANSACTION_SELECTED" for ev in persisted_conv.agent_events)
