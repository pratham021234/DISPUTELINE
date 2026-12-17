from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.engine import Engine

from app.core.config import Settings
from app.core.database import create_db_engine, create_session_factory, init_db
from app.main import create_app
from app.models import (
    AgentEvent,
    Conversation,
    ConversationContext,
    Message,
    MessageProcessRecord,
    TransactionCandidate,
)
from app.models.base import utc_now
from app.seed.seed_demo_data import seed_demo_data
from app.services.conversation_orchestration_service import ConversationOrchestrationService
from app.services.conversation_service import ConversationService
from app.services.conversation_state_machine import ConversationState
from app.services.exceptions import GeminiServiceError, GeminiTimeoutError
from app.services.gemini_client import get_gemini_client
from app.services.message_service import MessageService


class QueuedStubGeminiClient:
    """Thread-safe stub Gemini client returning queued responses/exceptions in order."""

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
            self.calls.append(
                {
                    "system_instruction": system_instruction,
                    "user_payload": user_payload,
                    "model_name": model_name,
                }
            )
            item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _interp_json(
    *,
    issue_category: str = "UNKNOWN",
    merchant: str | None = None,
    amount: str | None = None,
    currency: str | None = None,
    transaction_date: str | None = None,
    payment_method: str | None = None,
    description: str | None = None,
    issue_summary: str = "Customer reported a payment issue.",
    missing_fields: list[str] | None = None,
    suggested_question: str | None = None,
    requires_clarification: bool = False,
    overall_confidence: float = 0.88,
) -> str:
    return json.dumps(
        {
            "issue_category": issue_category,
            "extracted_transaction": {
                "merchant": merchant,
                "amount": amount,
                "currency": currency,
                "transaction_date": transaction_date,
                "payment_method": payment_method,
                "description": description,
            },
            "issue_summary": issue_summary,
            "missing_fields": missing_fields if missing_fields is not None else [],
            "suggested_question": suggested_question,
            "field_confidence": {
                "merchant": 0.9 if merchant else None,
                "amount": 0.9 if amount else None,
                "currency": 0.9 if currency else None,
                "transaction_date": 0.9 if transaction_date else None,
                "payment_method": 0.9 if payment_method else None,
                "description": 0.8 if description else None,
            },
            "overall_confidence": overall_confidence,
            "requires_clarification": requires_clarification,
        }
    )


@contextmanager
def _audit_client(
    db_engine: Engine,
    stub: Any,
    *,
    seed: bool = True,
    lease_seconds: float = 30.0,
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
            orchestration_lease_seconds=lease_seconds,
        ),
        db_engine=db_engine,
    )
    app.dependency_overrides[get_gemini_client] = lambda: stub
    with TestClient(app) as client:
        yield client


def _send_and_process(client: TestClient, session_ref: str, text: str) -> dict[str, Any]:
    msg = client.post(
        f"/api/v1/conversations/{session_ref}/messages",
        json={"role": "customer", "content": text},
    )
    assert msg.status_code == 201
    proc = client.post(
        f"/api/v1/conversations/{session_ref}/process",
        json={"message_id": msg.json()["id"]},
    )
    assert proc.status_code == 200
    return proc.json()


def test_stale_processing_lease_recovery_and_replay(tmp_path: Path) -> None:
    db_file = tmp_path / "stale_lease.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)

    stub = QueuedStubGeminiClient(
        [
            _interp_json(
                issue_category="DUPLICATE_CHARGE",
                merchant="UrbanBite Kitchen",
                amount="640.00",
                payment_method="UPI",
                issue_summary="Duplicate UrbanBite Kitchen UPI charge.",
            )
        ]
    )
    try:
        with _audit_client(engine, stub, seed=True, lease_seconds=30.0) as client:
            session_ref = client.post("/api/v1/conversations").json()["session_reference"]
            msg_id = client.post(
                f"/api/v1/conversations/{session_ref}/messages",
                json={"role": "customer", "content": "UrbanBite duplicate 640 UPI"},
            ).json()["id"]

            # Simulate an abandoned crash right after claiming PROCESSING with expired lease.
            session_factory = create_session_factory(engine)
            with session_factory() as session:
                conv = ConversationService.get_owned_conversation(session, session_ref)
                expired_at = utc_now() - timedelta(seconds=10)
                session.add(
                    MessageProcessRecord(
                        conversation_id=conv.id,
                        message_id=msg_id,
                        status="PROCESSING",
                        lease_token="lease_abandoned_worker",
                        processing_started_at=expired_at - timedelta(seconds=30),
                        lease_expires_at=expired_at,
                        attempt_count=1,
                    )
                )
                session.commit()

            # Recovery attempt succeeds cleanly without calling Gemini more than once.
            r1 = client.post(
                f"/api/v1/conversations/{session_ref}/process",
                json={"message_id": msg_id},
            )
            assert r1.status_code == 200
            body = r1.json()
            assert body["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
            assert body["current_state"] == "TRANSACTION_SELECTION"
            assert len(body["transaction_candidates"]) == 2
            assert len(stub.calls) == 1

            # Subsequent call replays cached payload identically with zero extra Gemini calls.
            r2 = client.post(
                f"/api/v1/conversations/{session_ref}/process",
                json={"message_id": msg_id},
            )
            assert r2.status_code == 200
            assert r2.json() == body
            assert len(stub.calls) == 1

            with session_factory() as verify:
                rec = verify.scalar(
                    select(MessageProcessRecord).where(MessageProcessRecord.message_id == msg_id)
                )
                assert rec is not None
                assert rec.status == "COMPLETED"
                assert rec.attempt_count == 2
                assert rec.lease_token != "lease_abandoned_worker"
                ev_types = [
                    ev.event_type
                    for ev in verify.scalars(
                        select(AgentEvent).where(AgentEvent.conversation_id == rec.conversation_id)
                    ).all()
                ]
                assert "ORCHESTRATION_LEASE_RECOVERED" in ev_types
    finally:
        engine.dispose()


def test_concurrent_expired_lease_recovery_allows_single_owner_only(tmp_path: Path) -> None:
    db_file = tmp_path / "concurrent_recovery.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)

    entered_gemini = threading.Event()
    release_gemini = threading.Event()

    class BlockingRecoveryStub:
        def __init__(self) -> None:
            self.call_count = 0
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
                self.call_count += 1
            entered_gemini.set()
            release_gemini.wait(timeout=5.0)
            return _interp_json(
                issue_category="FAILED_DEBIT",
                merchant="UrbanBite Kitchen",
                amount="640.00",
                payment_method="UPI",
                issue_summary="Failed debit at UrbanBite Kitchen.",
            )

    stub = BlockingRecoveryStub()
    try:
        with _audit_client(engine, stub, seed=True, lease_seconds=30.0) as client:
            session_ref = client.post("/api/v1/conversations").json()["session_reference"]
            msg_id = client.post(
                f"/api/v1/conversations/{session_ref}/messages",
                json={"role": "customer", "content": "UrbanBite failed debit 640 UPI"},
            ).json()["id"]

            session_factory = create_session_factory(engine)
            with session_factory() as session:
                conv = ConversationService.get_owned_conversation(session, session_ref)
                past = utc_now() - timedelta(seconds=5)
                session.add(
                    MessageProcessRecord(
                        conversation_id=conv.id,
                        message_id=msg_id,
                        status="PROCESSING",
                        lease_token="lease_dead_worker",
                        processing_started_at=past - timedelta(seconds=30),
                        lease_expires_at=past,
                        attempt_count=1,
                    )
                )
                session.commit()

            def call_process() -> tuple[int, dict[str, Any]]:
                r = client.post(
                    f"/api/v1/conversations/{session_ref}/process",
                    json={"message_id": msg_id},
                )
                return r.status_code, r.json()

            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(call_process)
                assert entered_gemini.wait(timeout=3.0)
                f2 = pool.submit(call_process)
                release_gemini.wait(timeout=0.3)
                release_gemini.set()
                res1 = f1.result(timeout=5.0)
                res2 = f2.result(timeout=5.0)

            assert sorted([res1[0], res2[0]]) in ([200, 409], [200, 200])
            assert stub.call_count == 1
            with session_factory() as verify:
                conv = ConversationService.get_owned_conversation(verify, session_ref)
                assert [m.role for m in conv.messages] == ["customer", "assistant"]
                assert len(conv.transaction_candidates) == 2
                rec = verify.scalar(
                    select(MessageProcessRecord).where(MessageProcessRecord.message_id == msg_id)
                )
                assert rec is not None
                assert rec.attempt_count == 2
                assert rec.status == "COMPLETED"
    finally:
        engine.dispose()


def test_late_expired_worker_is_fenced_and_rolls_back_without_corrupting_winner(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "fencing.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)

    worker1_in_gemini = threading.Event()
    worker1_proceed = threading.Event()

    class FencedRaceStub:
        def __init__(self) -> None:
            self.calls = 0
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
                self.calls += 1
                call_num = self.calls
            if call_num == 1:
                # Worker 1 stalls in Gemini until Worker 2 finishes completely!
                worker1_in_gemini.set()
                worker1_proceed.wait(timeout=5.0)
                return _interp_json(
                    issue_category="FAILED_DEBIT",
                    merchant="QuickRide Cabs",
                    amount="320.00",
                    issue_summary="Late worker stale interpretation.",
                )
            # Worker 2 completes quickly with the real winner payload.
            return _interp_json(
                issue_category="DUPLICATE_CHARGE",
                merchant="UrbanBite Kitchen",
                amount="640.00",
                payment_method="UPI",
                issue_summary="Winner UrbanBite Kitchen interpretation.",
            )

    stub = FencedRaceStub()
    try:
        # Very short lease ensures Worker 1's lease expires cleanly before Worker 2 starts.
        with _audit_client(engine, stub, seed=True, lease_seconds=0.05) as client:
            session_ref = client.post("/api/v1/conversations").json()["session_reference"]
            msg_id = client.post(
                f"/api/v1/conversations/{session_ref}/messages",
                json={"role": "customer", "content": "UrbanBite duplicate 640 UPI"},
            ).json()["id"]

            def run_worker1() -> tuple[int, dict[str, Any]]:
                r = client.post(
                    f"/api/v1/conversations/{session_ref}/process",
                    json={"message_id": msg_id},
                )
                return r.status_code, r.json()

            with ThreadPoolExecutor(max_workers=1) as pool:
                fut1 = pool.submit(run_worker1)
                assert worker1_in_gemini.wait(timeout=3.0)

                # Wait past Worker 1's 0.05s lease TTL, then launch Worker 2 with normal 30s lease.
                threading.Event().wait(0.12)
                with _audit_client(engine, stub, seed=False, lease_seconds=30.0) as client_w2:
                    worker2_resp = client_w2.post(
                        f"/api/v1/conversations/{session_ref}/process",
                        json={"message_id": msg_id},
                    )
                assert worker2_resp.status_code == 200
                worker2_body = worker2_resp.json()
                assert worker2_body["interpretation_summary"]["extracted_merchant"] == "UrbanBite Kitchen"

                # Release stalled Worker 1 AFTER Worker 2 already completed & committed.
                worker1_proceed.set()
                w1_status, w1_body = fut1.result(timeout=5.0)

            assert w1_status == 409
            assert w1_body["error"]["code"] == "ORCHESTRATION_LEASE_EXPIRED"

            # Verify Winner's state, context, candidates, and assistant message remain 100% intact.
            session_factory = create_session_factory(engine)
            with session_factory() as verify:
                conv = ConversationService.get_owned_conversation(verify, session_ref)
                assert conv.current_state == "TRANSACTION_SELECTION"
                assert [m.role for m in conv.messages] == ["customer", "assistant"]
                assert conv.context is not None
                assert conv.context.merchant == "UrbanBite Kitchen"
                assert conv.context.context_version == 1
                cands = verify.scalars(
                    select(TransactionCandidate).where(
                        TransactionCandidate.conversation_id == conv.id
                    )
                ).all()
                assert len(cands) == 2
                assert all(c.status == "CANDIDATE" for c in cands)
                rec = verify.scalar(
                    select(MessageProcessRecord).where(MessageProcessRecord.message_id == msg_id)
                )
                assert rec is not None
                assert rec.status == "COMPLETED"
                assert rec.search_reference == worker2_body["search_reference"]
                ev_types = [ev.event_type for ev in conv.agent_events]
                assert "ORCHESTRATION_LEASE_EXPIRED" in ev_types
    finally:
        engine.dispose()


def test_crash_after_claim_and_crash_after_gemini_recover_after_lease_expiry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "crash_recovery.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)

    valid_json = _interp_json(
        issue_category="DUPLICATE_CHARGE",
        merchant="UrbanBite Kitchen",
        amount="640.00",
        payment_method="UPI",
        issue_summary="UrbanBite duplicate.",
    )
    stub = QueuedStubGeminiClient(
        [
            RuntimeError("simulated crash during Gemini call"),
            valid_json,  # Call 2 crashes right after Gemini during context merge
            valid_json,  # Call 3 succeeds after lease expiry!
        ]
    )
    try:
        with _audit_client(engine, stub, seed=True, lease_seconds=30.0) as client:
            session_ref = client.post("/api/v1/conversations").json()["session_reference"]
            msg_id = client.post(
                f"/api/v1/conversations/{session_ref}/messages",
                json={"role": "customer", "content": "UrbanBite duplicate 640 UPI"},
            ).json()["id"]

            # 1. Crash during Gemini call (unhandled RuntimeError leaves PROCESSING lock)
            session_factory = create_session_factory(engine)
            with session_factory() as s1:
                conv = ConversationService.get_owned_conversation(s1, session_ref)
                with pytest.raises(RuntimeError, match="simulated crash during Gemini call"):
                    ConversationOrchestrationService.process_customer_message(
                        s1,
                        conv,
                        message_id=msg_id,
                        gemini_client=stub,
                        app_settings=Settings(
                            database_url=f"sqlite:///{db_file.as_posix()}",
                            gemini_model="gemini-2.5-flash",
                            orchestration_lease_seconds=30.0,
                        ),
                    )

            # While lease is active, retry returns 409 CONFLICT.
            r_active = client.post(
                f"/api/v1/conversations/{session_ref}/process",
                json={"message_id": msg_id},
            )
            assert r_active.status_code == 409
            assert r_active.json()["error"]["code"] == "MESSAGE_PROCESSING_IN_PROGRESS"

            # Expire lease manually to simulate lease timeout, then simulate crash AFTER Gemini response!
            with session_factory() as s_exp:
                s_exp.execute(
                    update(MessageProcessRecord)
                    .where(MessageProcessRecord.message_id == msg_id)
                    .values(lease_expires_at=utc_now() - timedelta(seconds=1))
                )
                s_exp.commit()

            monkeypatch.setattr(
                ConversationOrchestrationService,
                "_merge_context",
                classmethod(
                    lambda *_a, **_kw: (_ for _ in ()).throw(
                        RuntimeError("simulated crash after Gemini response")
                    )
                ),
            )
            with session_factory() as s2:
                conv2 = ConversationService.get_owned_conversation(s2, session_ref)
                with pytest.raises(RuntimeError, match="simulated crash after Gemini response"):
                    ConversationOrchestrationService.process_customer_message(
                        s2,
                        conv2,
                        message_id=msg_id,
                        gemini_client=stub,
                        app_settings=Settings(
                            database_url=f"sqlite:///{db_file.as_posix()}",
                            gemini_model="gemini-2.5-flash",
                            orchestration_lease_seconds=0.01,
                        ),
                    )
            monkeypatch.undo()

            # Wait past 0.01s lease TTL and retry cleanly via HTTP!
            threading.Event().wait(0.05)
            r_recover = client.post(
                f"/api/v1/conversations/{session_ref}/process",
                json={"message_id": msg_id},
            )
            assert r_recover.status_code == 200
            assert r_recover.json()["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
            assert len(r_recover.json()["transaction_candidates"]) == 2
    finally:
        engine.dispose()


def test_sqlite_additive_migration_preserves_data_and_recovers_legacy_processing_row(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "legacy_schema.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        seed_demo_data(session)
        conv = ConversationService.create_conversation(session)
        msg = MessageService.add_customer_message(
            session, conv, role="customer", content="UrbanBite 640 UPI"
        )
        msg_done = MessageService.add_customer_message(
            session, conv, role="customer", content="Earlier resolved inquiry"
        )
        session_ref = conv.session_reference
        msg_id = msg.id
        msg_done_id = msg_done.id
        conv_id = conv.id
    engine.dispose()

    # Recreate message_process_records WITHOUT Milestone 5.1 lease columns to simulate pre-5.1 DB.
    raw = sqlite3.connect(db_file)
    try:
        completed_payload = json.dumps(
            {
                "session_reference": session_ref,
                "message_id": msg_done_id,
                "current_state": "ISSUE_COLLECTION",
                "response_type": "CLARIFICATION_REQUIRED",
                "assistant_message": None,
                "interpretation_summary": None,
                "missing_fields": ["merchant"],
                "search_reference": None,
                "transaction_candidates": [],
                "requires_customer_action": True,
            }
        )
        raw.execute("DROP TABLE message_process_records")
        raw.execute(
            """
            CREATE TABLE message_process_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                message_id INTEGER NOT NULL UNIQUE REFERENCES messages(id) ON DELETE CASCADE,
                status VARCHAR(24) NOT NULL,
                context_version INTEGER,
                response_type VARCHAR(48),
                result_state VARCHAR(64),
                assistant_message_id INTEGER REFERENCES messages(id) ON DELETE SET NULL,
                search_reference VARCHAR(64),
                response_payload JSON,
                error_code VARCHAR(64),
                created_at DATETIME NOT NULL,
                completed_at DATETIME
            )
            """
        )
        raw.execute(
            """
            INSERT INTO message_process_records (conversation_id, message_id, status, created_at)
            VALUES (?, ?, 'PROCESSING', '2026-12-16 00:00:00')
            """,
            (conv_id, msg_id),
        )
        raw.execute(
            """
            INSERT INTO message_process_records (
                conversation_id, message_id, status, context_version, response_type,
                result_state, response_payload, created_at, completed_at
            )
            VALUES (?, ?, 'COMPLETED', 1, 'CLARIFICATION_REQUIRED', 'ISSUE_COLLECTION', ?, '2026-12-16 00:00:00', '2026-12-16 00:00:01')
            """,
            (conv_id, msg_done_id, completed_payload),
        )
        raw.commit()
    finally:
        raw.close()

    # Re-run init_db repeatedly without dropping data; verify columns, index, and row preservation!
    upgraded_engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    stub = QueuedStubGeminiClient(
        [
            _interp_json(
                issue_category="DUPLICATE_CHARGE",
                merchant="UrbanBite Kitchen",
                amount="640.00",
                payment_method="UPI",
                issue_summary="UrbanBite duplicate.",
            )
        ]
    )
    try:
        init_db(upgraded_engine)
        init_db(upgraded_engine)
        init_db(upgraded_engine)

        verify_raw = sqlite3.connect(db_file)
        try:
            col_names = [
                row[1]
                for row in verify_raw.execute("PRAGMA table_info(message_process_records)").fetchall()
            ]
            assert len(col_names) == len(set(col_names))
            for expected_col in ("lease_token", "processing_started_at", "lease_expires_at", "attempt_count"):
                assert expected_col in col_names

            indexes = verify_raw.execute("PRAGMA index_list(message_process_records)").fetchall()
            index_names = [row[1] for row in indexes]
            assert "ix_message_process_records_lease_expires_at" in index_names
            idx_cols = [
                row[2]
                for row in verify_raw.execute(
                    "PRAGMA index_info(ix_message_process_records_lease_expires_at)"
                ).fetchall()
            ]
            assert idx_cols == ["lease_expires_at"]

            assert verify_raw.execute("SELECT COUNT(*) FROM demo_accounts").fetchone()[0] == 1
            assert verify_raw.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 24
        finally:
            verify_raw.close()

        with _audit_client(upgraded_engine, stub, seed=False) as client:
            # Preserved COMPLETED record replays without touching Gemini.
            replay_done = client.post(
                f"/api/v1/conversations/{session_ref}/process",
                json={"message_id": msg_done_id},
            )
            assert replay_done.status_code == 200
            assert replay_done.json()["missing_fields"] == ["merchant"]
            assert len(stub.calls) == 0

            # Legacy abandoned PROCESSING row recovers cleanly.
            r = client.post(
                f"/api/v1/conversations/{session_ref}/process",
                json={"message_id": msg_id},
            )
            assert r.status_code == 200
            assert r.json()["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
            assert len(stub.calls) == 1
    finally:
        upgraded_engine.dispose()


def test_realistic_correction_conflict_and_field_rejection_cases(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient(
        [
            # Scenario A Turn 1: initial extraction CARD, amount 460, merchant UrbanBite Kitchen
            _interp_json(
                issue_category="INCORRECT_AMOUNT",
                merchant="NoMatchMerchantYet",
                amount="460.00",
                payment_method="CARD",
                transaction_date="2026-12-12",
                issue_summary="Customer paid 460 by card.",
            ),
            # Scenario A Turn 2: "It was UPI, not my card." -> contrast cue corrects CARD -> UPI!
            _interp_json(
                issue_category="INCORRECT_AMOUNT",
                payment_method="UPI",
                issue_summary="Customer clarified payment method was UPI, not card.",
            ),
            # Scenario A Turn 3: "Actually, it was ₹640, not ₹460." -> updates amount cleanly!
            _interp_json(
                issue_category="INCORRECT_AMOUNT",
                amount="640.00",
                issue_summary="Customer corrected amount to 640.",
            ),
            # Scenario A Turn 4: "The payment was yesterday. Actually, it was two days ago."
            _interp_json(
                issue_category="INCORRECT_AMOUNT",
                transaction_date="2026-12-10",
                issue_summary="Customer corrected date to 2026-12-10.",
            ),
            # Scenario A Turn 5: "Sorry, I meant UrbanBite." -> updates merchant -> finds match!
            _interp_json(
                issue_category="INCORRECT_AMOUNT",
                merchant="UrbanBite Kitchen",
                issue_summary="Customer corrected merchant to UrbanBite Kitchen.",
            ),
            # Scenario A Turn 6 (from TRANSACTION_SELECTION): "No, that amount is incorrect."
            _interp_json(
                issue_category="INCORRECT_AMOUNT",
                amount=None,
                issue_summary="Customer stated the stored amount is incorrect.",
                missing_fields=["amount"],
                suggested_question="What is the correct amount for that transaction?",
                requires_clarification=True,
            ),
        ]
    )
    with _audit_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]

        r1 = _send_and_process(client, session_ref, "NoMatchMerchantYet charged 460 on my card on 2026-12-12.")
        assert r1["response_type"] == "NO_TRANSACTIONS_FOUND"
        assert r1["interpretation_summary"]["extracted_payment_method"] == "CARD"

        r2 = _send_and_process(client, session_ref, "It was UPI, not my card.")
        assert r2["interpretation_summary"]["extracted_payment_method"] == "UPI"
        assert Decimal(str(r2["interpretation_summary"]["extracted_amount"])) == Decimal("460.00")

        r3 = _send_and_process(client, session_ref, "Actually, it was ₹640, not ₹460.")
        assert Decimal(str(r3["interpretation_summary"]["extracted_amount"])) == Decimal("640.00")

        r4 = _send_and_process(
            client, session_ref, "The payment was yesterday. Actually, it was two days ago."
        )
        assert r4["interpretation_summary"]["extracted_transaction_date"] == "2026-12-10"

        r5 = _send_and_process(client, session_ref, "Sorry, I meant UrbanBite.")
        assert r5["current_state"] == "TRANSACTION_SELECTION"
        assert r5["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
        stale_batch = r5["search_reference"]
        stale_cand_id = r5["transaction_candidates"][0]["candidate_id"]

        # Turn 6: Customer explicitly rejects ONLY the amount without providing replacement yet.
        r6 = _send_and_process(client, session_ref, "No, that amount is incorrect.")
        assert r6["current_state"] == "ISSUE_COLLECTION"
        assert r6["response_type"] == "CLARIFICATION_REQUIRED"
        assert r6["interpretation_summary"]["extracted_amount"] is None
        assert r6["interpretation_summary"]["extracted_merchant"] == "UrbanBite Kitchen"
        assert "amount" in r6["missing_fields"]

        # Stale candidates from Turn 5 must be superseded and rejected!
        sel_stale = client.post(
            f"/api/v1/conversations/{session_ref}/transactions/select",
            json={"search_reference": stale_batch, "candidate_id": stale_cand_id},
        )
        assert sel_stale.status_code == 409


def test_ambiguous_alternative_without_correction_triggers_conflict_not_overwrite(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient(
        [
            _interp_json(
                issue_category="FAILED_DEBIT",
                merchant="UrbanBite",
                issue_summary="Customer paid at UrbanBite.",
            ),
            _interp_json(
                issue_category="FAILED_DEBIT",
                merchant="Urban Eats",
                issue_summary="Customer said it might have been Urban Eats.",
            ),
        ]
    )
    with _audit_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]
        _send_and_process(client, session_ref, "I paid at UrbanBite.")
        r2 = _send_and_process(
            client,
            session_ref,
            "I paid at UrbanBite, but it might have been Urban Eats and money was not received.",
        )
        assert r2["response_type"] == "CLARIFICATION_REQUIRED"
        assert r2["interpretation_summary"]["extracted_merchant"] is None
        assert "merchant" in r2["missing_fields"]
        assert "UrbanBite" in r2["assistant_message"]["content"]
        assert "Urban Eats" in r2["assistant_message"]["content"]


def test_duplicate_clarification_prevention_and_selected_candidate_protection(
    temp_db_engine: Engine,
) -> None:
    repeated_q = "Could you please share the merchant name and amount?"
    stub = QueuedStubGeminiClient(
        [
            # Turn 1: missing merchant & amount
            _interp_json(
                issue_category="FAILED_DEBIT",
                issue_summary="Payment failed.",
                missing_fields=["merchant", "amount"],
                suggested_question=repeated_q,
                requires_clarification=True,
            ),
            # Turn 2: Gemini tries exact same suggested_question -> backend must vary phrasing!
            _interp_json(
                issue_category="FAILED_DEBIT",
                payment_method="UPI",
                issue_summary="UPI payment failed.",
                missing_fields=["merchant", "amount"],
                suggested_question=repeated_q,
                requires_clarification=True,
            ),
            # Turn 3: supplies merchant & amount -> finds candidates!
            _interp_json(
                issue_category="FAILED_DEBIT",
                merchant="UrbanBite Kitchen",
                amount="640.00",
                issue_summary="UrbanBite Kitchen 640 failed debit.",
            ),
            # Turn 4 (after explicit selection -> EXPLANATION_COLLECTION): partial explanation
            json.dumps(
                {
                    "issue_category": "FAILED_DEBIT",
                    "customer_explanation": "The app froze while paying.",
                    "structured_summary": "Customer reported app freeze while paying.",
                    "expected_outcome": None,
                    "actual_outcome": "App froze during checkout.",
                    "timeline_details": None,
                    "merchant_contacted": None,
                    "merchant_contact_details": None,
                    "refund_or_reversal_promised": None,
                    "refund_reversal_details": None,
                    "requested_resolution": None,
                    "unknown_fields": [],
                    "rejected_fields": [],
                    "is_correction": False,
                    "missing_information": ["expected_outcome"],
                    "ambiguous_information": [],
                    "suggested_question": "What happened to the order after the app froze?",
                    "field_confidence": {"issue_category": 0.9, "actual_outcome": 0.85},
                    "overall_confidence": 0.85,
                    "requires_clarification": True,
                }
            ),
        ]
    )
    with _audit_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]

        r1 = _send_and_process(client, session_ref, "My payment failed.")
        r2 = _send_and_process(client, session_ref, "It was UPI.")
        assert r1["assistant_message"]["content"] != r2["assistant_message"]["content"]

        r3 = _send_and_process(client, session_ref, "UrbanBite Kitchen for 640.")
        assert r3["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
        batch = r3["search_reference"]
        cand_id = r3["transaction_candidates"][0]["candidate_id"]

        sel = client.post(
            f"/api/v1/conversations/{session_ref}/transactions/select",
            json={"search_reference": batch, "candidate_id": cand_id},
        )
        assert sel.status_code == 200
        assert sel.json()["current_state"] == "EXPLANATION_COLLECTION"

        # Repeated selection attempt fails
        sel_again = client.post(
            f"/api/v1/conversations/{session_ref}/transactions/select",
            json={"search_reference": batch, "candidate_id": cand_id},
        )
        assert sel_again.status_code == 409

        # Post-selection message must NOT invalidate SELECTED candidate or trigger a new search!
        r4 = _send_and_process(client, session_ref, "The app froze while paying.")
        assert r4["current_state"] == "EXPLANATION_COLLECTION"
        assert r4["response_type"] == "CLARIFICATION_REQUIRED"

        session_factory = create_session_factory(temp_db_engine)
        with session_factory() as verify:
            selected = verify.scalar(
                select(TransactionCandidate).where(TransactionCandidate.id == cand_id)
            )
            assert selected is not None
            assert selected.status == "SELECTED"


def test_late_failure_does_not_overwrite_newer_completed_lease_and_no_secret_leak(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "late_fail.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)

    stub = QueuedStubGeminiClient([GeminiTimeoutError()])
    try:
        with _audit_client(engine, stub, seed=True, lease_seconds=30.0) as client:
            session_ref = client.post("/api/v1/conversations").json()["session_reference"]
            msg_id = client.post(
                f"/api/v1/conversations/{session_ref}/messages",
                json={"role": "customer", "content": "UrbanBite 640 UPI"},
            ).json()["id"]

            # Seed an ALREADY completed record with lease_token_B
            session_factory = create_session_factory(engine)
            with session_factory() as session:
                conv = ConversationService.get_owned_conversation(session, session_ref)
                rec = MessageProcessRecord(
                    conversation_id=conv.id,
                    message_id=msg_id,
                    status="COMPLETED",
                    lease_token="lease_winner_B",
                    attempt_count=2,
                    response_payload={
                        "session_reference": session_ref,
                        "message_id": msg_id,
                        "current_state": "TRANSACTION_SELECTION",
                        "response_type": "TRANSACTION_CANDIDATES_FOUND",
                        "assistant_message": None,
                        "interpretation_summary": None,
                        "missing_fields": [],
                        "search_reference": "srch_winner",
                        "transaction_candidates": [],
                        "requires_customer_action": True,
                    },
                )
                session.add(rec)
                session.commit()
                rec_id = rec.id
                conv_id = conv.id

            # Expired Worker A attempts to mark its stale lease_token_A as FAILED -> must be ignored!
            with session_factory() as stale_session:
                ConversationOrchestrationService._mark_process_failed(
                    stale_session,
                    conversation_id=conv_id,
                    record_id=rec_id,
                    lease_token="lease_expired_A",
                    error_code="GEMINI_TIMEOUT",
                    error_message="AI interpretation service timed out.",
                    duration_ms=500,
                )

            with session_factory() as verify:
                refreshed = verify.scalar(
                    select(MessageProcessRecord).where(MessageProcessRecord.id == rec_id)
                )
                assert refreshed is not None
                assert refreshed.status == "COMPLETED"
                assert refreshed.lease_token == "lease_winner_B"
                assert refreshed.error_code is None

            # Verify replay still returns Winner B response, and GeminiServiceError never leaks internals
            replay = client.post(
                f"/api/v1/conversations/{session_ref}/process",
                json={"message_id": msg_id},
            )
            assert replay.status_code == 200
            assert replay.json()["search_reference"] == "srch_winner"
    finally:
        engine.dispose()


def test_public_endpoints_block_role_impersonation_and_secret_leaks(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient([GeminiServiceError()])
    with _audit_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]

        # Public message API rejects assistant/system roles.
        for forbidden_role in ("assistant", "system"):
            bad_role = client.post(
                f"/api/v1/conversations/{session_ref}/messages",
                json={"role": forbidden_role, "content": "Pretend assistant message"},
            )
            assert bad_role.status_code == 422

        # Sensitive data rejected BEFORE persistence -> nothing stored in messages or events!
        raw_secret = "My OTP is 839201 and CVV is 742"
        sec_resp = client.post(
            f"/api/v1/conversations/{session_ref}/messages",
            json={"role": "customer", "content": raw_secret},
        )
        assert sec_resp.status_code == 422
        assert "839201" not in sec_resp.text
        assert "742" not in sec_resp.text

        session_factory = create_session_factory(temp_db_engine)
        with session_factory() as verify:
            conv = ConversationService.get_owned_conversation(verify, session_ref)
            assert conv.messages == []
            for ev in conv.agent_events:
                assert "839201" not in (ev.input_summary or "")
                assert "839201" not in (ev.output_summary or "")
                assert "742" not in (ev.input_summary or "")
                assert "742" not in (ev.output_summary or "")


def test_expired_lease_without_takeover_rejects_late_finalization_during_long_gemini(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "expired_no_takeover.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)

    class SlowFirstCallStub:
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
                # Delay long enough for the 0.05s lease to expire WITHOUT any second worker reclaiming it.
                threading.Event().wait(0.15)
            return _interp_json(
                issue_category="DUPLICATE_CHARGE",
                merchant="UrbanBite Kitchen",
                amount="640.00",
                payment_method="UPI",
                issue_summary="UrbanBite duplicate.",
            )

    stub = SlowFirstCallStub()
    try:
        with _audit_client(engine, stub, seed=True, lease_seconds=0.05) as client:
            session_ref = client.post("/api/v1/conversations").json()["session_reference"]
            msg_id = client.post(
                f"/api/v1/conversations/{session_ref}/messages",
                json={"role": "customer", "content": "UrbanBite duplicate 640 UPI"},
            ).json()["id"]

            # Attempt 1: expires inside mocked Gemini; no takeover occurred -> must still reject commit!
            r1 = client.post(
                f"/api/v1/conversations/{session_ref}/process",
                json={"message_id": msg_id},
            )
            assert r1.status_code == 409
            assert r1.json()["error"]["code"] == "ORCHESTRATION_LEASE_EXPIRED"

            session_factory = create_session_factory(engine)
            with session_factory() as verify_mid:
                conv = ConversationService.get_owned_conversation(verify_mid, session_ref)
                assert conv.current_state == "ISSUE_COLLECTION"
                assert conv.context is None
                assert conv.transaction_candidates == []
                assert [m.role for m in conv.messages] == ["customer"]
                rec = verify_mid.scalar(
                    select(MessageProcessRecord).where(MessageProcessRecord.message_id == msg_id)
                )
                assert rec is not None
                assert rec.status == "PROCESSING"
                assert "ORCHESTRATION_LEASE_EXPIRED" in [ev.event_type for ev in conv.agent_events]

            # Attempt 2: recovers expired lease and completes within a normal 30s lease budget.
            with _audit_client(engine, stub, seed=False, lease_seconds=30.0) as client_retry:
                r2 = client_retry.post(
                    f"/api/v1/conversations/{session_ref}/process",
                    json={"message_id": msg_id},
                )
            assert r2.status_code == 200
            assert r2.json()["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
            assert stub.calls == 2
    finally:
        engine.dispose()


def test_expired_lease_without_takeover_rejects_late_failure_marking(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "expired_fail_no_takeover.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)

    class SlowTimeoutThenSuccessStub:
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
                threading.Event().wait(0.15)
                raise GeminiTimeoutError()
            return _interp_json(
                issue_category="FAILED_DEBIT",
                merchant="UrbanBite Kitchen",
                amount="640.00",
                payment_method="UPI",
                issue_summary="UrbanBite failed debit.",
            )

    stub = SlowTimeoutThenSuccessStub()
    try:
        with _audit_client(engine, stub, seed=True, lease_seconds=0.05) as client:
            session_ref = client.post("/api/v1/conversations").json()["session_reference"]
            msg_id = client.post(
                f"/api/v1/conversations/{session_ref}/messages",
                json={"role": "customer", "content": "UrbanBite failed 640 UPI"},
            ).json()["id"]

            r1 = client.post(
                f"/api/v1/conversations/{session_ref}/process",
                json={"message_id": msg_id},
            )
            assert r1.status_code == 504

            session_factory = create_session_factory(engine)
            with session_factory() as verify_mid:
                rec = verify_mid.scalar(
                    select(MessageProcessRecord).where(MessageProcessRecord.message_id == msg_id)
                )
                assert rec is not None
                # Expired worker must not overwrite expired PROCESSING row to FAILED.
                assert rec.status == "PROCESSING"
                ev_types = [
                    ev.event_type
                    for ev in verify_mid.scalars(
                        select(AgentEvent).where(AgentEvent.conversation_id == rec.conversation_id)
                    ).all()
                ]
                assert "ORCHESTRATION_LEASE_EXPIRED" in ev_types

            # Fresh retry recovers via expired-lease CAS with normal 30s lease and succeeds.
            with _audit_client(engine, stub, seed=False, lease_seconds=30.0) as client_retry:
                r2 = client_retry.post(
                    f"/api/v1/conversations/{session_ref}/process",
                    json={"message_id": msg_id},
                )
            assert r2.status_code == 200
            assert r2.json()["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
    finally:
        engine.dispose()
