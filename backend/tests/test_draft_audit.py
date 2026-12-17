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
    ConversationContext,
    DemoAccount,
    DisputeCase,
    DisputeDraft,
    Message,
    Transaction,
)
from app.models.base import utc_now
from app.seed.seed_demo_data import seed_demo_data
from app.services.conversation_service import ConversationService
from app.services.conversation_state_machine import ConversationState
from app.services.dispute_draft_service import DisputeDraftService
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
    customer_explanation: str | None = None,
    structured_summary: str = "Duplicate charge summary.",
    expected_outcome: str | None = None,
    actual_outcome: str | None = None,
    timeline_details: str | None = None,
    merchant_contacted: bool | None = None,
    merchant_contact_details: str | None = None,
    refund_reversal_details: str | None = None,
    requested_resolution: str | None = None,
    is_correction: bool = False,
    suggested_question: str | None = None,
    requires_clarification: bool = False,
) -> str:
    return json.dumps(
        {
            "issue_category": issue_category,
            "customer_explanation": customer_explanation,
            "structured_summary": structured_summary,
            "expected_outcome": expected_outcome,
            "actual_outcome": actual_outcome,
            "timeline_details": timeline_details,
            "merchant_contacted": merchant_contacted,
            "merchant_contact_details": merchant_contact_details,
            "refund_or_reversal_promised": None,
            "refund_reversal_details": refund_reversal_details,
            "requested_resolution": requested_resolution,
            "unknown_fields": [],
            "rejected_fields": [],
            "is_correction": is_correction,
            "missing_information": [],
            "ambiguous_information": [],
            "suggested_question": suggested_question,
            "field_confidence": {"issue_category": 0.9},
            "overall_confidence": 0.9,
            "requires_clarification": requires_clarification,
        }
    )


@contextmanager
def _audit_client(
    db_engine: Engine,
    stub: Any,
    *,
    seed: bool = True,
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
        ),
        db_engine=db_engine,
    )
    app.dependency_overrides[get_gemini_client] = lambda: stub
    with TestClient(app) as client:
        yield client


def _reach_draft_v1(client: TestClient, session_ref: str) -> dict[str, Any]:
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
    assert p2["response_type"] == "DRAFT_PREPARED"
    return p2["dispute_draft"]


def test_simultaneous_patch_same_expected_version_allows_one_winner_and_409_conflict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "patch_race.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)

    stub = QueuedStubGeminiClient(
        [
            _search_interp(),
            _exp_interp(
                expected_outcome="Single payment for meal.",
                actual_outcome="Charged twice.",
                requested_resolution="Original resolution",
            ),
        ]
    )
    barrier = threading.Barrier(2, timeout=5.0)
    orig_prepare = DisputeDraftService.prepare_or_update_draft

    @classmethod  # type: ignore[misc]
    def synchronized_prepare(cls: Any, *args: Any, **kwargs: Any) -> Any:
        # Both concurrent PATCH threads pause here AFTER reading v1 context & draft,
        # reproducing a deterministic read-modify-write race before the SQL CAS UPDATE!
        barrier.wait()
        return orig_prepare.__func__(cls, *args, **kwargs)

    try:
        with _audit_client(engine, stub, seed=True) as client:
            session_ref = client.post("/api/v1/conversations").json()["session_reference"]
            d1 = _reach_draft_v1(client, session_ref)
            assert d1["draft_version"] == 1

            monkeypatch.setattr(
                DisputeDraftService, "prepare_or_update_draft", synchronized_prepare
            )

            def do_patch(resolution_val: str) -> tuple[int, dict[str, Any]]:
                r = client.patch(
                    f"/api/v1/conversations/{session_ref}/draft",
                    json={"expected_version": 1, "requested_resolution": resolution_val},
                )
                return r.status_code, r.json()

            with ThreadPoolExecutor(max_workers=2) as pool:
                f_a = pool.submit(do_patch, "Reverse duplicate via Branch A")
                f_b = pool.submit(do_patch, "Store credit via Branch B")
                res_a = f_a.result(timeout=6.0)
                res_b = f_b.result(timeout=6.0)

            monkeypatch.undo()
            outcomes = sorted([res_a[0], res_b[0]])
            assert outcomes == [200, 409]
            winner = res_a[1] if res_a[0] == 200 else res_b[1]
            loser = res_b[1] if res_a[0] == 200 else res_a[1]

            assert winner["draft"]["draft_version"] == 2
            assert loser["error"]["code"] == "STALE_DRAFT_VERSION"
            assert loser["error"]["details"]["expected_version"] == 1

            # Verify exactly ONE active draft (v2) exists and zero lost updates occurred.
            session_factory = create_session_factory(engine)
            with session_factory() as verify:
                drafts = verify.scalars(
                    select(DisputeDraft).order_by(DisputeDraft.draft_version.asc())
                ).all()
                assert [(d.draft_version, d.status) for d in drafts] == [
                    (1, "SUPERSEDED"),
                    (2, "READY_FOR_REVIEW"),
                ]
                assert drafts[1].requested_resolution == winner["draft"]["requested_resolution"]
                assert verify.scalars(select(DisputeCase)).all() == []
    finally:
        engine.dispose()


def test_stale_version_stale_hash_and_noop_corrections(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient(
        [
            _search_interp(),
            _exp_interp(
                expected_outcome="Single charge.",
                actual_outcome="Charged twice.",
                requested_resolution="Reverse duplicate charge",
            ),
        ]
    )
    with _audit_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]
        d1 = _reach_draft_v1(client, session_ref)

        # No-op correction with identical value does NOT create a new version!
        noop = client.patch(
            f"/api/v1/conversations/{session_ref}/draft",
            json={
                "expected_version": 1,
                "expected_content_hash": d1["content_hash"],
                "requested_resolution": "Reverse duplicate charge",
            },
        )
        assert noop.status_code == 200
        assert noop.json()["version_created"] is False
        assert noop.json()["draft"]["draft_version"] == 1
        assert noop.json()["draft"]["content_hash"] == d1["content_hash"]

        # Valid change creates v2
        v2 = client.patch(
            f"/api/v1/conversations/{session_ref}/draft",
            json={
                "expected_version": 1,
                "requested_resolution": "Direct bank reversal",
                "mark_unknown_fields": ["merchant_contacted"],
            },
        )
        assert v2.status_code == 200
        assert v2.json()["version_created"] is True
        assert v2.json()["draft"]["draft_version"] == 2
        assert v2.json()["draft"]["merchant_contacted"] is None
        assert "merchant_contacted" in v2.json()["draft"]["missing_or_unknown_fields"]

        # Stale expected_version=1 fails with 409 STALE_DRAFT_VERSION
        stale_ver = client.patch(
            f"/api/v1/conversations/{session_ref}/draft",
            json={"expected_version": 1, "requested_resolution": "Old overwrite"},
        )
        assert stale_ver.status_code == 409
        assert stale_ver.json()["error"]["code"] == "STALE_DRAFT_VERSION"
        assert stale_ver.json()["error"]["details"]["current_version"] == 2

        # Right version=2 with wrong expected_content_hash fails with 409 STALE_DRAFT_VERSION
        stale_hash = client.patch(
            f"/api/v1/conversations/{session_ref}/draft",
            json={
                "expected_version": 2,
                "expected_content_hash": d1["content_hash"],
                "requested_resolution": "Hash mismatch",
            },
        )
        assert stale_hash.status_code == 409
        assert stale_hash.json()["error"]["code"] == "STALE_DRAFT_VERSION"


def test_atomic_rollback_on_patch_failure_then_retry_succeeds(
    temp_db_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = QueuedStubGeminiClient(
        [
            _search_interp(),
            _exp_interp(expected_outcome="Single charge.", actual_outcome="Charged twice."),
        ]
    )
    with _audit_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]
        d1 = _reach_draft_v1(client, session_ref)

        session_factory = create_session_factory(temp_db_engine)
        with session_factory() as before_sess:
            conv_before = ConversationService.get_owned_conversation(before_sess, session_ref)
            events_before = len(conv_before.agent_events)
            msgs_before = len(conv_before.messages)
            ctx_ver_before = conv_before.context.context_version

        # Simulate DB error right at assistant message insertion AFTER context/draft/transition flush!
        monkeypatch.setattr(
            MessageService,
            "add_assistant_message",
            staticmethod(
                lambda *_a, **_kw: (_ for _ in ()).throw(
                    OperationalError("INSERT", {}, Exception("assistant insert boom"))
                )
            ),
        )
        fail_resp = client.patch(
            f"/api/v1/conversations/{session_ref}/draft",
            json={"expected_version": 1, "clear_fields": ["expected_outcome"]},
        )
        assert fail_resp.status_code == 500
        monkeypatch.undo()

        # Verify zero partial mutations: draft stays v1 READY_FOR_REVIEW, state stays DRAFT_REVIEW,
        # no orphaned DRAFT_CORRECTED event, no context bump!
        with session_factory() as mid_sess:
            conv_mid = ConversationService.get_owned_conversation(mid_sess, session_ref)
            assert conv_mid.current_state == ConversationState.DRAFT_REVIEW.value
            assert conv_mid.context.context_version == ctx_ver_before
            assert len(conv_mid.agent_events) == events_before
            assert len(conv_mid.messages) == msgs_before
            drafts = mid_sess.scalars(select(DisputeDraft)).all()
            assert [(d.draft_version, d.status, d.content_hash) for d in drafts] == [
                (1, "READY_FOR_REVIEW", d1["content_hash"])
            ]

        # Retry with the same expected_version=1 succeeds cleanly!
        retry_resp = client.patch(
            f"/api/v1/conversations/{session_ref}/draft",
            json={"expected_version": 1, "clear_fields": ["expected_outcome"]},
        )
        assert retry_resp.status_code == 200
        assert retry_resp.json()["draft"]["draft_version"] == 2
        assert retry_resp.json()["current_state"] == "EXPLANATION_COLLECTION"


def test_forged_internal_fields_oversized_empty_malformed_and_unicode_secret_payloads(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient(
        [
            _search_interp(),
            _exp_interp(expected_outcome="Single charge.", actual_outcome="Charged twice."),
        ]
    )
    with _audit_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]
        d1 = _reach_draft_v1(client, session_ref)

        forged_payloads = [
            {"expected_version": 1, "draft_version": 99, "requested_resolution": "X"},
            {"expected_version": 1, "status": "CONFIRMED", "requested_resolution": "X"},
            {"expected_version": 1, "field_provenance": {"hacked": True}, "requested_resolution": "X"},
            {"expected_version": 1, "content_hash": "0" * 64, "requested_resolution": "X"},
            {"expected_version": 1, "selected_transaction": {"amount": "1.00"}},
            {"expected_version": 1, "account_id": 1, "requested_resolution": "X"},
            {"expected_version": 1},  # Empty edit
            {"expected_version": 1, "requested_resolution": "   "},  # Whitespace-only
            {"expected_version": 1, "requested_resolution": "A" * 301},  # Oversized >300
            {"expected_version": 1, "issue_category": "UNKNOWN"},  # Unsupported UNKNOWN
            {"expected_version": 1, "mark_unknown_fields": ["customer_explanation"]},
            {"expected_version": 1, "requested_resolution": "Reverse", "clear_fields": ["requested_resolution"]},
            {"expected_version": 1, "customer_explanation": "P\u200bIN is \uff11\uff12\uff13\uff14"},  # Unicode secret
            {"expected_version": 1, "merchant_contact_details": "Full card \uff14\uff15\uff13\uff12\uff11\uff11\uff11\uff11\uff12\uff12\uff12\uff12\uff13\uff13\uff13\uff13"},
        ]
        for payload in forged_payloads:
            r = client.patch(f"/api/v1/conversations/{session_ref}/draft", json=payload)
            assert r.status_code == 422
            assert "1234" not in r.text
            assert "4532" not in r.text

        # Missing expected_version also rejected cleanly
        assert (
            client.patch(
                f"/api/v1/conversations/{session_ref}/draft",
                json={"requested_resolution": "Missing version"},
            ).status_code
            == 422
        )

        # Verify draft remained completely unmutated at v1
        fetched = client.get(f"/api/v1/conversations/{session_ref}/draft").json()
        assert fetched["draft_version"] == 1
        assert fetched["content_hash"] == d1["content_hash"]


def test_conversational_correction_after_direct_patch_and_concurrent_patch_during_process(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "patch_during_process.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)

    entered_gemini = threading.Event()
    release_gemini = threading.Event()

    class CoordinatedStub:
        def __init__(self) -> None:
            self.calls = 0

        def generate_structured_interpretation(
            self,
            *,
            system_instruction: str,
            user_payload: str,
            response_schema: type[BaseModel],
            model_name: str,
            timeout_seconds: float,
        ) -> str:
            self.calls += 1
            if self.calls == 1:
                return _search_interp()
            if self.calls == 2:
                return _exp_interp(
                    issue_category="DUPLICATE_CHARGE",
                    expected_outcome="Single payment for order.",
                    actual_outcome="Debited twice.",
                )
            if self.calls == 3:
                # Pause inside Gemini on Turn 3 while client executes a direct PATCH /draft!
                entered_gemini.set()
                release_gemini.wait(timeout=5.0)
                # Gemini returns non-correction old paraphrase for expected_outcome + updates timeline!
                return _exp_interp(
                    issue_category="DUPLICATE_CHARGE",
                    expected_outcome="Old AI paraphrase that must NOT clobber PATCH!",
                    timeline_details="Restaurant order at 12:30 PM",
                    is_correction=False,
                )
            return _exp_interp(
                issue_category="INCORRECT_AMOUNT",
                customer_explanation="Actually the restaurant billed higher than menu price.",
                structured_summary="Category revised to INCORRECT_AMOUNT.",
                is_correction=True,
            )

    stub = CoordinatedStub()
    try:
        with _audit_client(engine, stub, seed=True) as client:
            session_ref = client.post("/api/v1/conversations").json()["session_reference"]
            d1 = _reach_draft_v1(client, session_ref)
            assert d1["draft_version"] == 1

            # Queue conversational Turn 3 while in DRAFT_REVIEW
            m3 = client.post(
                f"/api/v1/conversations/{session_ref}/messages",
                json={"role": "customer", "content": "Order took place at 12:30 PM."},
            ).json()["id"]

            def run_process() -> tuple[int, dict[str, Any]]:
                r = client.post(
                    f"/api/v1/conversations/{session_ref}/process",
                    json={"message_id": m3},
                )
                return r.status_code, r.json()

            with ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(run_process)
                assert entered_gemini.wait(timeout=3.0)

                # While /process holds message lease inside Gemini, execute direct PATCH v1 -> v2!
                p2 = client.patch(
                    f"/api/v1/conversations/{session_ref}/draft",
                    json={
                        "expected_version": 1,
                        "expected_outcome": "Explicit customer PATCH expected outcome",
                        "merchant_contacted": True,
                    },
                )
                assert p2.status_code == 200
                assert p2.json()["draft"]["draft_version"] == 2

                # Release /process -> must expire_all(), read fresh PATCH v2 context, preserve PATCH's
                # CUSTOMER_CORRECTION expected_outcome & merchant_contacted, add timeline, and create v3!
                release_gemini.set()
                proc_status, proc_body = fut.result(timeout=5.0)

            assert proc_status == 200
            assert proc_body["response_type"] == "DRAFT_UPDATED"
            d3 = proc_body["dispute_draft"]
            assert d3["draft_version"] == 3
            assert d3["expected_outcome"] == "Explicit customer PATCH expected outcome"
            assert d3["field_provenance"]["expected_outcome"]["source"] == "CUSTOMER_CORRECTION"
            assert d3["merchant_contacted"] is True
            assert d3["timeline_details"] == "Restaurant order at 12:30 PM"

            # Explicit conversational category change after PATCH -> v4
            m4 = client.post(
                f"/api/v1/conversations/{session_ref}/messages",
                json={"role": "customer", "content": "Actually it was an incorrect amount charged."},
            ).json()["id"]
            p4 = client.post(
                f"/api/v1/conversations/{session_ref}/process",
                json={"message_id": m4},
            ).json()
            assert p4["dispute_draft"]["draft_version"] == 4
            assert p4["dispute_draft"]["issue_category"] == "INCORRECT_AMOUNT"
            # Original verbatim explanation from Turn 2 still preserved inside raw_customer_notes & cumulative explanation!
            assert "Charged twice for one meal order." in p4["dispute_draft"]["customer_explanation"]
    finally:
        engine.dispose()


def test_concurrent_prepare_or_update_draft_db_constraint_allows_single_active_only(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "concurrent_active_draft.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)

    try:
        session_factory = create_session_factory(engine)
        with session_factory() as setup_sess:
            account = DemoAccount(
                account_reference="ACCT-ACT-001",
                display_name="Active Draft Race Tester",
                currency="INR",
            )
            setup_sess.add(account)
            setup_sess.flush()
            tx = Transaction(
                account_id=account.id,
                transaction_reference="TXN-ACT-001",
                merchant="Merchant A",
                amount=Decimal("500.00"),
                currency="INR",
                payment_method="UPI",
                transaction_date=utc_now(),
                description="Test tx",
                status="COMPLETED",
            )
            conv = Conversation(
                session_reference="SESS-ACT-001",
                account_id=account.id,
                current_state="EXPLANATION_COLLECTION",
            )
            setup_sess.add_all([tx, conv])
            setup_sess.commit()
            conv_id = conv.id
            tx_id = tx.id

        # Synchronize two separate DB sessions attempting to insert active v1 & v2 concurrently
        # WITHOUT superseding -> partial unique index uq_dispute_drafts_one_active_per_conv rejects second!
        barrier = threading.Barrier(2, timeout=5.0)

        def insert_active(ver: int, ref: str) -> bool:
            with session_factory() as s:
                s.add(
                    DisputeDraft(
                        conversation_id=conv_id,
                        transaction_id=tx_id,
                        draft_reference=ref,
                        issue_category="FAILED_DEBIT",
                        explanation=f"Attempt {ver}",
                        draft_version=ver,
                        status="READY_FOR_REVIEW",
                    )
                )
                barrier.wait()
                try:
                    s.commit()
                    return True
                except IntegrityError:
                    s.rollback()
                    return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            r1 = pool.submit(insert_active, 1, "dft_race_1")
            r2 = pool.submit(insert_active, 2, "dft_race_2")
            outcomes = sorted([r1.result(timeout=5.0), r2.result(timeout=5.0)])

        assert outcomes == [False, True]
    finally:
        engine.dispose()


def test_pre_milestone_6_migration_preserves_existing_active_draft_and_creates_indexes(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "pre_m6_existing_draft.db"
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
        raw.execute("DROP TABLE dispute_drafts")
        raw.execute(
            """
            CREATE TABLE dispute_drafts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                transaction_id INTEGER NOT NULL REFERENCES transactions(id) ON DELETE RESTRICT,
                issue_category VARCHAR(64) NOT NULL,
                explanation TEXT NOT NULL,
                draft_version INTEGER NOT NULL,
                status VARCHAR(32) NOT NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            )
            """
        )
        raw.execute(
            """
            INSERT INTO dispute_drafts (
                conversation_id, transaction_id, issue_category, explanation, draft_version, status, created_at, updated_at
            )
            VALUES (?, ?, 'FAILED_DEBIT', 'Pre-M6 existing active draft', 1, 'DRAFT', '2026-12-16 00:00:00', '2026-12-16 00:00:00')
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
            row = conn.execute(
                "SELECT draft_version, status, explanation FROM dispute_drafts WHERE conversation_id = ?",
                (conv_id,),
            ).fetchone()
            assert row == (1, "DRAFT", "Pre-M6 existing active draft")
            idx_names = {
                r[1] for r in conn.execute("PRAGMA index_list(dispute_drafts)").fetchall()
            }
            assert "uq_dispute_drafts_one_active_per_conv" in idx_names
            assert "ix_dispute_drafts_draft_reference" in idx_names
            assert conn.execute("SELECT COUNT(*) FROM demo_accounts").fetchone()[0] == 1
            assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 24
        finally:
            conn.close()
    finally:
        migrated.dispose()
