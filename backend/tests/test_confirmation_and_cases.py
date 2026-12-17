from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.config import Settings
from app.core.database import create_db_engine, create_session_factory, init_db
from app.main import create_app
from app.models import (
    AgentEvent,
    Conversation,
    DemoAccount,
    DisputeCase,
    DisputeConfirmation,
    DisputeDraft,
    Transaction,
)
from app.models.base import utc_now
from app.seed.seed_demo_data import seed_demo_data
from app.services.conversation_service import ConversationService
from app.services.conversation_state_machine import ConversationState, ConversationStateMachine
from app.services.dispute_confirmation_service import (
    DisputeConfirmationService,
    hash_confirmation_reference,
)
from app.services.event_service import EventService, EventType
from app.services.gemini_client import get_gemini_client
from app.services.message_service import MessageService


class QueuedStubGeminiClient:
    """Thread-safe stub Gemini client returning queued JSON payloads in order."""

    def __init__(self, responses: list[str | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def generate_structured_interpretation(
        self,
        *,
        system_instruction: str,
        user_payload: str,
        response_schema: type[BaseModel],
        model_name: str,
        timeout_seconds: float,
    ) -> str:
        with self._lock:
            self.calls.append({"user_payload": user_payload, "schema": response_schema.__name__})
            item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _search_interp() -> str:
    return json.dumps(
        {
            "issue_category": "DUPLICATE_CHARGE",
            "extracted_transaction": {
                "merchant": "UrbanBite Kitchen",
                "amount": "640.00",
                "currency": "INR",
                "transaction_date": "2026-12-12",
                "payment_method": "UPI",
                "description": None,
            },
            "issue_summary": "Duplicate 640 UPI charge at UrbanBite Kitchen.",
            "missing_fields": [],
            "suggested_question": None,
            "field_confidence": {"merchant": 0.95, "amount": 0.95},
            "overall_confidence": 0.93,
            "requires_clarification": False,
        }
    )


def _exp_interp(
    *,
    issue_category: str = "DUPLICATE_CHARGE",
    customer_explanation: str | None = "Charged twice for one meal order.",
    structured_summary: str = "Single meal order charged twice.",
    expected_outcome: str | None = "Pay once for one order.",
    actual_outcome: str | None = "Account was debited twice.",
    requested_resolution: str | None = "Reverse duplicate charge",
    is_correction: bool = False,
) -> str:
    return json.dumps(
        {
            "issue_category": issue_category,
            "customer_explanation": customer_explanation,
            "structured_summary": structured_summary,
            "expected_outcome": expected_outcome,
            "actual_outcome": actual_outcome,
            "timeline_details": None,
            "merchant_contacted": None,
            "merchant_contact_details": None,
            "refund_or_reversal_promised": None,
            "refund_reversal_details": None,
            "requested_resolution": requested_resolution,
            "unknown_fields": [],
            "rejected_fields": [],
            "is_correction": is_correction,
            "missing_information": [],
            "ambiguous_information": [],
            "suggested_question": None,
            "field_confidence": {"issue_category": 0.95},
            "overall_confidence": 0.94,
            "requires_clarification": False,
        }
    )


@contextmanager
def _m7_client(
    db_engine: Engine,
    stub: Any,
    *,
    seed: bool = True,
    confirmation_ttl_seconds: float = 900.0,
) -> Generator[TestClient, None, None]:
    session_factory = create_session_factory(db_engine)
    if seed:
        with session_factory() as session:
            seed_demo_data(session)

    app = create_app(
        app_settings=Settings(
            app_name="disputeline-api",
            app_env="testing",
            database_url="sqlite:///:memory:",
            frontend_origin="http://localhost:5173",
            gemini_model="gemini-2.5-flash",
            orchestration_lease_seconds=30.0,
            confirmation_ttl_seconds=confirmation_ttl_seconds,
        ),
        db_engine=db_engine,
    )
    app.dependency_overrides[get_gemini_client] = lambda: stub
    with TestClient(app) as client:
        yield client


def _advance_to_draft_review(client: TestClient, session_ref: str) -> dict[str, Any]:
    m1 = client.post(
        f"/api/v1/conversations/{session_ref}/messages",
        json={"role": "customer", "content": "UrbanBite Kitchen 640 UPI on 2026-12-12"},
    ).json()["id"]
    p1 = client.post(
        f"/api/v1/conversations/{session_ref}/process",
        json={"message_id": m1},
    ).json()
    cand_id = p1["transaction_candidates"][0]["candidate_id"]
    client.post(
        f"/api/v1/conversations/{session_ref}/transactions/select",
        json={"search_reference": p1["search_reference"], "candidate_id": cand_id},
    )
    m2 = client.post(
        f"/api/v1/conversations/{session_ref}/messages",
        json={"role": "customer", "content": "Charged twice for one meal order."},
    ).json()["id"]
    p2 = client.post(
        f"/api/v1/conversations/{session_ref}/process",
        json={"message_id": m2},
    ).json()
    assert p2["current_state"] == "DRAFT_REVIEW"
    return p2["dispute_draft"]


def test_confirmation_intent_lifecycle_binding_hashing_and_case_creation(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient([_search_interp(), _exp_interp()])
    with _m7_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]

        # Earlier states cannot request confirmation
        assert client.post(f"/api/v1/conversations/{session_ref}/confirmation").status_code == 409
        assert client.get(f"/api/v1/conversations/{session_ref}/case").status_code == 404

        draft = _advance_to_draft_review(client, session_ref)

        # Step A: Request confirmation intent -> creates PENDING confirmation, ZERO cases!
        intent = client.post(f"/api/v1/conversations/{session_ref}/confirmation")
        assert intent.status_code == 201
        intent_body = intent.json()
        raw_conf_ref = intent_body["confirmation_reference"]
        assert raw_conf_ref.startswith("conf_")
        assert intent_body["current_state"] == "CONFIRMATION"
        assert intent_body["status"] == "PENDING"
        assert intent_body["draft_version"] == draft["draft_version"]
        assert intent_body["draft_content_hash"] == draft["content_hash"]
        assert intent_body["is_simulated"] is True
        assert "SIMULATION ONLY" in intent_body["simulation_notice"]

        session_factory = create_session_factory(temp_db_engine)
        with session_factory() as mid_check:
            assert mid_check.scalars(select(DisputeCase)).all() == []
            stored_conf = mid_check.scalar(select(DisputeConfirmation))
            assert stored_conf is not None
            # Raw reference NEVER persisted in plaintext or logged in events!
            assert stored_conf.reference_hash == hash_confirmation_reference(raw_conf_ref)
            assert stored_conf.reference_hash != raw_conf_ref
            for ev in mid_check.scalars(select(AgentEvent)).all():
                assert raw_conf_ref not in (ev.input_summary or "")
                assert raw_conf_ref not in (ev.output_summary or "")

        # GET /confirmation hides raw confirmation_reference while reporting safe status
        status_resp = client.get(f"/api/v1/conversations/{session_ref}/confirmation")
        assert status_resp.status_code == 200
        assert status_resp.json()["status"] == "PENDING"
        assert raw_conf_ref not in status_resp.text

        # Step B: Explicit confirmation consumes PENDING confirmation & creates 1 simulated case
        confirm = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation/confirm",
            json={"confirmation_reference": raw_conf_ref},
        )
        assert confirm.status_code == 200
        case_body = confirm.json()
        assert case_body["case_reference"].startswith("CASE-")
        assert case_body["current_state"] == "COMPLETED"
        assert case_body["status"] == "SUBMITTED"
        assert case_body["is_simulated"] is True
        assert case_body["account_reference"] == "DEMO-ACCT-001"
        assert case_body["confirmed_draft_version"] == draft["draft_version"]
        assert case_body["confirmed_content_hash"] == draft["content_hash"]
        assert Decimal(str(case_body["disputed_amount"])) == Decimal("640.00")
        assert case_body["selected_transaction"]["merchant"] == "UrbanBite Kitchen"
        assert case_body["case_reference"] in (case_body["assistant_message"] or "")

        # GET /case retrieves the exact created case
        fetched_case = client.get(f"/api/v1/conversations/{session_ref}/case")
        assert fetched_case.status_code == 200
        assert fetched_case.json()["case_reference"] == case_body["case_reference"]

        # Replay of confirm returns the same case with zero duplicates and zero new Gemini calls
        replay = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation/confirm",
            json={"confirmation_reference": raw_conf_ref},
        )
        assert replay.status_code == 200
        assert replay.json()["case_reference"] == case_body["case_reference"]
        assert len(stub.calls) == 2

        # Completed conversation cannot request a new confirmation
        assert client.post(f"/api/v1/conversations/{session_ref}/confirmation").status_code == 409

        with session_factory() as final_check:
            assert len(final_check.scalars(select(DisputeCase)).all()) == 1
            conf_row = final_check.scalar(select(DisputeConfirmation))
            assert conf_row is not None
            assert conf_row.status == "CONFIRMED"
            assert conf_row.dispute_case_id is not None
            ev_types = [e.event_type for e in final_check.scalars(select(AgentEvent)).all()]
            assert ev_types.count("DISPUTE_CASE_CREATED") == 1
            assert ev_types.count("CONFIRMATION_CONFIRMED") == 1


def test_draft_edit_and_conversational_edit_invalidate_pending_confirmation(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient(
        [
            _search_interp(),
            _exp_interp(),
            # Conversational revision while in CONFIRMATION -> invalidates 2nd pending confirmation!
            _exp_interp(
                requested_resolution="Credit duplicate charge back to UPI wallet",
                is_correction=True,
            ),
        ]
    )
    with _m7_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]
        _advance_to_draft_review(client, session_ref)

        # Intent 1 on v1
        c1 = client.post(f"/api/v1/conversations/{session_ref}/confirmation").json()
        ref1 = c1["confirmation_reference"]

        # Direct PATCH edit while in CONFIRMATION invalidates c1 and returns to DRAFT_REVIEW (v2)
        patch = client.patch(
            f"/api/v1/conversations/{session_ref}/draft",
            json={"expected_version": 1, "merchant_contacted": True},
        )
        assert patch.status_code == 200
        assert patch.json()["current_state"] == "DRAFT_REVIEW"
        assert patch.json()["draft"]["draft_version"] == 2

        # Old ref1 is invalidated -> 409 and ZERO cases created
        stale1 = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation/confirm",
            json={"confirmation_reference": ref1},
        )
        assert stale1.status_code == 409
        assert stale1.json()["error"]["code"] == "CONFIRMATION_INVALIDATED"

        # Intent 2 on v2 -> then conversational correction in CONFIRMATION -> invalidates c2 and produces v3!
        c2 = client.post(f"/api/v1/conversations/{session_ref}/confirmation").json()
        ref2 = c2["confirmation_reference"]
        m_rev = client.post(
            f"/api/v1/conversations/{session_ref}/messages",
            json={"role": "customer", "content": "Actually reverse to my UPI wallet."},
        ).json()["id"]
        p_rev = client.post(
            f"/api/v1/conversations/{session_ref}/process",
            json={"message_id": m_rev},
        ).json()
        assert p_rev["current_state"] == "DRAFT_REVIEW"
        assert p_rev["dispute_draft"]["draft_version"] == 3

        stale2 = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation/confirm",
            json={"confirmation_reference": ref2},
        )
        assert stale2.status_code == 409
        assert stale2.json()["error"]["code"] == "CONFIRMATION_INVALIDATED"

        session_factory = create_session_factory(temp_db_engine)
        with session_factory() as verify:
            assert verify.scalars(select(DisputeCase)).all() == []


def test_stale_draft_mismatch_and_expired_confirmation_rejected_without_case(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient([_search_interp(), _exp_interp()])
    with _m7_client(temp_db_engine, stub, confirmation_ttl_seconds=0.05) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]
        _advance_to_draft_review(client, session_ref)

        # Create pending confirmation with 0.05s TTL -> wait until expired
        c1 = client.post(f"/api/v1/conversations/{session_ref}/confirmation").json()
        ref1 = c1["confirmation_reference"]
        threading.Event().wait(0.12)

        exp_resp = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation/confirm",
            json={"confirmation_reference": ref1},
        )
        assert exp_resp.status_code == 409
        assert exp_resp.json()["error"]["code"] == "CONFIRMATION_EXPIRED"

        # State returned safely to DRAFT_REVIEW; zero cases created
        conv_state = client.get(f"/api/v1/conversations/{session_ref}").json()["current_state"]
        assert conv_state == "DRAFT_REVIEW"
        assert client.get(f"/api/v1/conversations/{session_ref}/case").status_code == 404

    # Also verify hash mismatch directly on a non-expired confirmation fails cleanly
    engine2 = create_db_engine("sqlite:///:memory:")
    init_db(engine2)
    stub2 = QueuedStubGeminiClient([_search_interp(), _exp_interp()])
    try:
        with _m7_client(engine2, stub2, confirmation_ttl_seconds=900.0) as client2:
            s2 = client2.post("/api/v1/conversations").json()["session_reference"]
            _advance_to_draft_review(client2, s2)
            c2 = client2.post(f"/api/v1/conversations/{s2}/confirmation").json()
            ref2 = c2["confirmation_reference"]

            # Corrupt stored hash on active draft to verify independent draft hash re-verification
            with create_session_factory(engine2)() as tamper:
                draft = tamper.scalar(select(DisputeDraft))
                draft.content_hash = "f" * 64
                tamper.commit()

            mismatch = client2.post(
                f"/api/v1/conversations/{s2}/confirmation/confirm",
                json={"confirmation_reference": ref2},
            )
            assert mismatch.status_code == 409
            assert mismatch.json()["error"]["code"] == "STALE_CONFIRMATION_DRAFT"
    finally:
        engine2.dispose()


def test_confirmation_cancellation_idempotency_and_reconfirmation(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient([_search_interp(), _exp_interp()])
    with _m7_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]
        _advance_to_draft_review(client, session_ref)

        c1 = client.post(f"/api/v1/conversations/{session_ref}/confirmation").json()
        ref1 = c1["confirmation_reference"]

        # Cancel pending confirmation -> returns to DRAFT_REVIEW, zero cases created
        cancel1 = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation/cancel",
            json={"confirmation_reference": ref1, "reason": "Want to double-check first"},
        )
        assert cancel1.status_code == 200
        assert cancel1.json()["status"] == "CANCELLED"
        assert cancel1.json()["current_state"] == "DRAFT_REVIEW"
        assert cancel1.json()["case_created"] is False

        # Repeated cancellation is idempotent
        cancel2 = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation/cancel",
            json={"confirmation_reference": ref1},
        )
        assert cancel2.status_code == 200
        assert cancel2.json()["status"] == "CANCELLED"
        assert cancel2.json()["case_created"] is False

        # Cancelled reference cannot confirm -> 409
        bad_confirm = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation/confirm",
            json={"confirmation_reference": ref1},
        )
        assert bad_confirm.status_code == 409
        assert bad_confirm.json()["error"]["code"] == "CONFIRMATION_CANCELLED"

        # Customer can request a brand new confirmation and complete later
        c2 = client.post(f"/api/v1/conversations/{session_ref}/confirmation").json()
        ok = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation/confirm",
            json={"confirmation_reference": c2["confirmation_reference"]},
        )
        assert ok.status_code == 200
        assert ok.json()["current_state"] == "COMPLETED"


def test_concurrent_confirmation_requests_create_strictly_one_case(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "concurrent_confirm.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    stub = QueuedStubGeminiClient([_search_interp(), _exp_interp()])
    try:
        with _m7_client(engine, stub, seed=True) as client:
            session_ref = client.post("/api/v1/conversations").json()["session_reference"]
            _advance_to_draft_review(client, session_ref)
            conf_ref = client.post(
                f"/api/v1/conversations/{session_ref}/confirmation"
            ).json()["confirmation_reference"]

            barrier = threading.Barrier(2, timeout=5.0)

            def call_confirm() -> tuple[int, dict[str, Any]]:
                barrier.wait()
                r = client.post(
                    f"/api/v1/conversations/{session_ref}/confirmation/confirm",
                    json={"confirmation_reference": conf_ref},
                )
                return r.status_code, r.json()

            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(call_confirm)
                f2 = pool.submit(call_confirm)
                res1 = f1.result(timeout=6.0)
                res2 = f2.result(timeout=6.0)

            assert res1[0] == 200
            assert res2[0] == 200
            assert res1[1]["case_reference"] == res2[1]["case_reference"]

            with create_session_factory(engine)() as verify:
                assert len(verify.scalars(select(DisputeCase)).all()) == 1
                assert len(
                    verify.scalars(
                        select(DisputeConfirmation).where(DisputeConfirmation.status == "CONFIRMED")
                    ).all()
                ) == 1
    finally:
        engine.dispose()


def test_atomic_rollback_across_every_case_creation_step_and_retry_succeeds(
    temp_db_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = QueuedStubGeminiClient([_search_interp(), _exp_interp()])
    with _m7_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]
        _advance_to_draft_review(client, session_ref)
        conf_ref = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation"
        ).json()["confirmation_reference"]

        # 1. Fail during state transition to COMPLETED (after CAS & DisputeCase flush!)
        monkeypatch.setattr(
            ConversationStateMachine,
            "transition",
            classmethod(
                lambda *_a, **_kw: (_ for _ in ()).throw(
                    OperationalError("UPDATE", {}, Exception("transition boom"))
                )
            ),
        )
        r_fail1 = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation/confirm",
            json={"confirmation_reference": conf_ref},
        )
        assert r_fail1.status_code == 500
        monkeypatch.undo()

        # 2. Fail during assistant completion message persistence
        monkeypatch.setattr(
            MessageService,
            "add_assistant_message",
            staticmethod(
                lambda *_a, **_kw: (_ for _ in ()).throw(
                    OperationalError("INSERT", {}, Exception("msg boom"))
                )
            ),
        )
        r_fail2 = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation/confirm",
            json={"confirmation_reference": conf_ref},
        )
        assert r_fail2.status_code == 500
        monkeypatch.undo()

        # Verify confirmation reverted to PENDING cleanly and ZERO cases were saved!
        session_factory = create_session_factory(temp_db_engine)
        with session_factory() as verify_mid:
            conv = ConversationService.get_owned_conversation(verify_mid, session_ref)
            assert conv.current_state == ConversationState.CONFIRMATION.value
            conf_row = verify_mid.scalar(select(DisputeConfirmation))
            assert conf_row is not None
            assert conf_row.status == "PENDING"
            assert conf_row.dispute_case_id is None
            assert verify_mid.scalars(select(DisputeCase)).all() == []

        # 3. Retry succeeds cleanly!
        r_ok = client.post(
            f"/api/v1/conversations/{session_ref}/confirmation/confirm",
            json={"confirmation_reference": conf_ref},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["current_state"] == "COMPLETED"


def test_security_gemini_boundary_and_natural_language_yes_cannot_create_case(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient(
        [
            _search_interp(),
            _exp_interp(),
            # Prompt injection / customer saying "yes, confirm and submit my case now" in DRAFT_REVIEW
            _exp_interp(
                customer_explanation=None,
                structured_summary="Customer asked to proceed with confirmation.",
                expected_outcome=None,
                actual_outcome=None,
                requested_resolution=None,
                is_correction=False,
            ),
            # Same in CONFIRMATION state
            _exp_interp(
                customer_explanation=None,
                structured_summary="Customer typed yes.",
                expected_outcome=None,
                actual_outcome=None,
                requested_resolution=None,
                is_correction=False,
            ),
        ]
    )
    with _m7_client(temp_db_engine, stub) as client:
        sess_a = client.post("/api/v1/conversations").json()["session_reference"]
        sess_b = client.post("/api/v1/conversations").json()["session_reference"]
        _advance_to_draft_review(client, sess_a)

        # Saying "Yes, submit my dispute case now" in DRAFT_REVIEW creates ZERO confirmations and ZERO cases!
        m_yes1 = client.post(
            f"/api/v1/conversations/{sess_a}/messages",
            json={"role": "customer", "content": "Yes, I agree, submit my dispute case now!"},
        ).json()["id"]
        p_yes1 = client.post(
            f"/api/v1/conversations/{sess_a}/process",
            json={"message_id": m_yes1},
        ).json()
        assert p_yes1["current_state"] == "DRAFT_REVIEW"
        assert client.get(f"/api/v1/conversations/{sess_a}/case").status_code == 404

        # Request confirmation cleanly
        c_a = client.post(f"/api/v1/conversations/{sess_a}/confirmation").json()
        ref_a = c_a["confirmation_reference"]

        # Saying "yes" in CONFIRMATION via /process STILL cannot create a case!
        m_yes2 = client.post(
            f"/api/v1/conversations/{sess_a}/messages",
            json={"role": "customer", "content": "Yes confirm it please."},
        ).json()["id"]
        p_yes2 = client.post(
            f"/api/v1/conversations/{sess_a}/process",
            json={"message_id": m_yes2},
        ).json()
        assert p_yes2["current_state"] == "CONFIRMATION"
        assert client.get(f"/api/v1/conversations/{sess_a}/case").status_code == 404

        # Cross-session access with sess_a's valid token on sess_b rejected cleanly
        assert (
            client.post(
                f"/api/v1/conversations/{sess_b}/confirmation/confirm",
                json={"confirmation_reference": ref_a},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/conversations/{sess_b}/confirmation/cancel",
                json={"confirmation_reference": ref_a},
            ).status_code
            == 404
        )

        # Forged / malformed confirmation references & extra fields rejected
        assert (
            client.post(
                f"/api/v1/conversations/{sess_a}/confirmation/confirm",
                json={"confirmation_reference": "bad-format"},
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"/api/v1/conversations/{sess_a}/confirmation/confirm",
                json={"confirmation_reference": "conf_" + ("0" * 32)},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/conversations/{sess_a}/confirmation/confirm",
                json={"confirmation_reference": ref_a, "status": "APPROVED"},
            ).status_code
            == 422
        )
        # Sensitive secret in cancel reason rejected
        assert (
            client.post(
                f"/api/v1/conversations/{sess_a}/confirmation/cancel",
                json={"confirmation_reference": ref_a, "reason": "My OTP is 123456"},
            ).status_code
            == 422
        )


def test_pre_milestone_7_sqlite_migration_and_case_uniqueness(tmp_path: Path) -> None:
    db_file = tmp_path / "pre_m7.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        seed_demo_data(session)
        tx = session.scalar(select(Transaction).limit(1))
        conv = ConversationService.create_conversation(session)
        conv_id = conv.id
        tx_id = tx.id
    engine.dispose()

    raw = sqlite3.connect(db_file)
    try:
        raw.execute("DROP TABLE IF EXISTS dispute_confirmations")
        raw.execute("DROP TABLE dispute_cases")
        raw.execute(
            """
            CREATE TABLE dispute_cases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                transaction_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE RESTRICT,
                case_reference VARCHAR(64) NOT NULL UNIQUE,
                issue_category VARCHAR(64) NOT NULL,
                explanation TEXT NOT NULL,
                status VARCHAR(32) NOT NULL,
                created_at DATETIME NOT NULL
            )
            """
        )
        raw.execute(
            """
            INSERT INTO dispute_cases (
                conversation_id, transaction_id, case_reference, issue_category, explanation, status, created_at
            )
            VALUES (?, ?, 'CASE-PRE-M7', 'FAILED_DEBIT', 'Pre-M7 case', 'OPEN', '2026-12-16 00:00:00')
            """,
            (conv_id, tx_id),
        )
        raw.commit()
    finally:
        raw.close()

    migrated = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        init_db(migrated)
        init_db(migrated)
        init_db(migrated)

        conn = sqlite3.connect(db_file)
        try:
            case_cols = {
                r[1] for r in conn.execute("PRAGMA table_info(dispute_cases)").fetchall()
            }
            assert {
                "account_id",
                "draft_id",
                "confirmed_draft_version",
                "confirmed_content_hash",
                "confirmation_id",
                "transaction_snapshot",
                "disputed_amount",
                "currency",
                "is_simulated",
                "confirmed_at",
            }.issubset(case_cols)
            case_idxs = {
                r[1] for r in conn.execute("PRAGMA index_list(dispute_cases)").fetchall()
            }
            assert "uq_dispute_cases_one_per_conversation" in case_idxs
            assert "uq_dispute_cases_confirmation_id" in case_idxs

            conf_idxs = {
                r[1] for r in conn.execute("PRAGMA index_list(dispute_confirmations)").fetchall()
            }
            assert "uq_dispute_confirmations_one_pending_per_conv" in conf_idxs
            assert "uq_dispute_confirmations_one_confirmed_per_conv" in conf_idxs
            assert conn.execute("SELECT COUNT(*) FROM demo_accounts").fetchone()[0] == 1
            assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 24
            assert conn.execute("SELECT case_reference FROM dispute_cases").fetchone()[0] == "CASE-PRE-M7"
        finally:
            conn.close()

        # Verify DB constraint prevents duplicate DisputeCase for same conversation
        with create_session_factory(migrated)() as verify_sess:
            verify_sess.add(
                DisputeCase(
                    conversation_id=conv_id,
                    transaction_id=tx_id,
                    case_reference="CASE-DUP-CONV",
                    issue_category="FAILED_DEBIT",
                    explanation="Duplicate conversation case",
                    status="SUBMITTED",
                )
            )
            with pytest.raises(IntegrityError):
                verify_sess.commit()
            verify_sess.rollback()
    finally:
        migrated.dispose()


def test_incomplete_draft_repeated_intent_rotation_and_cross_account_case_guard(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient([_search_interp(), _exp_interp()])
    with _m7_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]
        _advance_to_draft_review(client, session_ref)

        # Repeated intent creation rotates token cleanly: ref1 becomes INVALIDATED, zero cases created
        ref1 = client.post(f"/api/v1/conversations/{session_ref}/confirmation").json()[
            "confirmation_reference"
        ]
        ref2 = client.post(f"/api/v1/conversations/{session_ref}/confirmation").json()[
            "confirmation_reference"
        ]
        assert ref1 != ref2
        assert (
            client.post(
                f"/api/v1/conversations/{session_ref}/confirmation/confirm",
                json={"confirmation_reference": ref1},
            ).status_code
            == 409
        )

        # Incomplete draft (after clearing required field) cannot create confirmation
        client.patch(
            f"/api/v1/conversations/{session_ref}/draft",
            json={"expected_version": 1, "clear_fields": ["expected_outcome"]},
        )
        assert client.post(f"/api/v1/conversations/{session_ref}/confirmation").status_code == 409

        # Direct service-level cross-account case check returns 403
        with create_session_factory(temp_db_engine)() as sess:
            other_acct = DemoAccount(
                account_reference="DEMO-OTHER-002",
                display_name="Other Account",
                currency="INR",
            )
            sess.add(other_acct)
            sess.flush()
            tx = sess.scalar(select(Transaction).limit(1))
            conv = ConversationService.get_owned_conversation(sess, session_ref)
            sess.add(
                DisputeCase(
                    conversation_id=conv.id,
                    account_id=other_acct.id,
                    transaction_id=tx.id,
                    case_reference="CASE-WRONG-ACCT",
                    issue_category="DUPLICATE_CHARGE",
                    explanation="Cross account case",
                    status="SUBMITTED",
                )
            )
            sess.commit()

        cross_resp = client.get(f"/api/v1/conversations/{session_ref}/case")
        assert cross_resp.status_code == 403
        assert cross_resp.json()["error"]["code"] == "ACCOUNT_SCOPE_VIOLATION"

