from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr
from sqlalchemy import event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import create_db_engine, create_session_factory, init_db
from app.main import create_app
from app.models import (
    AgentEvent,
    Conversation,
    ConversationContext,
    DisputeCase,
    DisputeConfirmation,
    DisputeDraft,
    Message,
    MessageProcessRecord,
    Transaction,
    TransactionCandidate,
)
from app.models.base import utc_now
from app.seed.seed_demo_data import seed_demo_data
from app.services.event_service import EventService, EventStatus, EventType
from app.services.exceptions import GeminiServiceError
from app.services.gemini_client import get_gemini_client

TEST_OPS_KEY = "ops_test_key_9f82c1e4a7b3d056"
TEST_GEMINI_KEY = "AIzaSyFakeTestKeyForOpsRedactionCheck12345"


class QueuedStubGeminiClient:
    """Offline deterministic Gemini stub returning queued structured JSON responses."""

    def __init__(self, responses: list[str | Exception]) -> None:
        self._responses = list(responses)

    def generate_structured_interpretation(
        self,
        *,
        system_instruction: str,
        user_payload: str,
        response_schema: type[BaseModel],
        model_name: str,
        timeout_seconds: float,
    ) -> str:
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _search_interp(merchant: str = "UrbanBite Kitchen", amount: str = "640.00") -> str:
    return json.dumps(
        {
            "issue_category": "DUPLICATE_CHARGE",
            "extracted_transaction": {
                "merchant": merchant,
                "amount": amount,
                "currency": "INR",
                "transaction_date": "2026-12-12",
                "payment_method": "UPI",
                "description": None,
            },
            "issue_summary": f"Duplicate {amount} UPI charge at {merchant}.",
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
    explanation: str = "Charged twice for one meal order.",
    resolution: str = "Reverse duplicate charge",
) -> str:
    return json.dumps(
        {
            "issue_category": issue_category,
            "customer_explanation": explanation,
            "structured_summary": f"{issue_category}: {explanation}",
            "expected_outcome": "Single debit only",
            "actual_outcome": "Debited twice",
            "timeline_details": "2026-12-12",
            "merchant_contacted": False,
            "merchant_contact_details": None,
            "refund_or_reversal_promised": None,
            "refund_reversal_details": None,
            "requested_resolution": resolution,
            "unknown_fields": [],
            "rejected_fields": [],
            "is_correction": False,
            "missing_information": [],
            "ambiguous_information": [],
            "suggested_question": None,
            "field_confidence": {"customer_explanation": 0.94},
            "overall_confidence": 0.92,
            "requires_clarification": False,
        }
    )


@contextmanager
def _build_env(
    tmp_path: Path,
    *,
    ops_api_key: str | None = TEST_OPS_KEY,
    seed: bool = True,
):
    db_file = tmp_path / "ops_test.db"
    settings = Settings(
        app_name="disputeline-ops-test",
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        gemini_api_key=SecretStr(TEST_GEMINI_KEY),
        ops_api_key=SecretStr(ops_api_key) if ops_api_key is not None else None,
    )
    engine = create_db_engine(settings.database_url)
    init_db(engine)
    session_factory = create_session_factory(engine)
    if seed:
        with session_factory() as db:
            seed_demo_data(db)

    app = create_app(app_settings=settings, db_engine=engine)
    with TestClient(app) as client:
        yield app, client, engine, session_factory
    engine.dispose()


def _ops_headers(key: str = TEST_OPS_KEY) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def _run_full_case_conversation(
    app: Any,
    client: TestClient,
    *,
    merchant: str = "UrbanBite Kitchen",
    amount: str = "640.00",
    issue_category: str = "DUPLICATE_CHARGE",
    with_draft_patch: bool = True,
) -> dict[str, Any]:
    """Drive a realistic conversation through confirmation and return refs/secrets."""
    stub = QueuedStubGeminiClient(
        [
            _search_interp(merchant=merchant, amount=amount),
            _exp_interp(issue_category=issue_category),
        ]
    )
    app.dependency_overrides[get_gemini_client] = lambda: stub
    try:
        conv_resp = client.post("/api/v1/conversations")
        assert conv_resp.status_code == 201
        conv = conv_resp.json()
        sess = conv["session_reference"]

        msg1 = client.post(
            f"/api/v1/conversations/{sess}/messages",
            json={
                "role": "customer",
                "content": f"{merchant} charged me {amount} via UPI on 2026-12-12.",
            },
        )
        assert msg1.status_code == 201
        proc1 = client.post(
            f"/api/v1/conversations/{sess}/process",
            json={"message_id": msg1.json()["id"]},
        )
        assert proc1.status_code == 200
        search_ref = proc1.json()["search_reference"]
        cand_id = proc1.json()["transaction_candidates"][0]["candidate_id"]

        sel = client.post(
            f"/api/v1/conversations/{sess}/transactions/select",
            json={"search_reference": search_ref, "candidate_id": cand_id},
        )
        assert sel.status_code == 200

        msg2 = client.post(
            f"/api/v1/conversations/{sess}/messages",
            json={
                "role": "customer",
                "content": "I only placed one order, please reverse the duplicate debit.",
            },
        )
        assert msg2.status_code == 201
        proc2 = client.post(
            f"/api/v1/conversations/{sess}/process",
            json={"message_id": msg2.json()["id"]},
        )
        assert proc2.status_code == 200
        assert proc2.json()["current_state"] == "DRAFT_REVIEW"

        # Replay proc2 explicitly to prove dashboard metrics do not double-count replays.
        proc2_replay = client.post(
            f"/api/v1/conversations/{sess}/process",
            json={"message_id": msg2.json()["id"]},
        )
        assert proc2_replay.status_code == 200

        invalidated_ref: str | None = None
        if with_draft_patch:
            intent1 = client.post(f"/api/v1/conversations/{sess}/confirmation")
            assert intent1.status_code == 201
            invalidated_ref = intent1.json()["confirmation_reference"]
            patch_resp = client.patch(
                f"/api/v1/conversations/{sess}/draft",
                json={
                    "expected_version": 1,
                    "requested_resolution": "Refund duplicate debit back to UPI source",
                },
            )
            assert patch_resp.status_code == 200

        intent_final = client.post(f"/api/v1/conversations/{sess}/confirmation")
        assert intent_final.status_code == 201
        confirm_ref = intent_final.json()["confirmation_reference"]

        confirmed = client.post(
            f"/api/v1/conversations/{sess}/confirmation/confirm",
            json={"confirmation_reference": confirm_ref},
        )
        assert confirmed.status_code == 200
        return {
            "conversation_id": conv["id"],
            "session_reference": sess,
            "case_reference": confirmed.json()["case_reference"],
            "confirm_ref": confirm_ref,
            "invalidated_ref": invalidated_ref,
            "msg1_id": msg1.json()["id"],
            "msg2_id": msg2.json()["id"],
        }
    finally:
        app.dependency_overrides.pop(get_gemini_client, None)


def test_ops_auth_fail_closed_constant_time_and_uniform_401(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Verify OPS_API_KEY unconfigured -> 503, missing/malformed/wrong -> uniform 401, no leakage."""
    ops_paths = (
        "/api/v1/ops/dashboard",
        "/api/v1/ops/cases",
        "/api/v1/ops/cases/CASE-000000000000",
        "/api/v1/ops/conversations",
        "/api/v1/ops/conversations/1",
        "/api/v1/ops/conversations/1/events",
        "/api/v1/ops/processing",
    )

    # 1. Unconfigured or whitespace-only OPS_API_KEY must fail closed (503).
    for unconfigured_val in (None, "   "):
        with _build_env(tmp_path / f"unconf_{unconfigured_val is None}", ops_api_key=unconfigured_val) as (
            _app,
            client,
            _engine,
            _sf,
        ):
            for path in ops_paths:
                res_no_hdr = client.get(path)
                assert res_no_hdr.status_code == 503
                assert res_no_hdr.json()["error"]["code"] == "OPS_NOT_CONFIGURED"

                res_with_hdr = client.get(path, headers=_ops_headers(TEST_OPS_KEY))
                assert res_with_hdr.status_code == 503
                assert res_with_hdr.json()["error"]["code"] == "OPS_NOT_CONFIGURED"

    # 2. Configured OPS_API_KEY rejects missing/malformed/incorrect credentials uniformly with 401.
    caplog.set_level(logging.DEBUG)
    with _build_env(tmp_path / "configured", ops_api_key=TEST_OPS_KEY) as (
        _app,
        client,
        _engine,
        _sf,
    ):
        bad_headers: list[dict[str, str]] = [
            {},
            {"Authorization": ""},
            {"Authorization": "Basic dXNlcjpwYXNz"},
            {"Authorization": "Bearer"},
            {"Authorization": "Bearer   "},
            {"Authorization": f"Bearer\t{TEST_OPS_KEY}"},
            {"Authorization": f"Bearer  {TEST_OPS_KEY}"},
            {"Authorization": f"Token {TEST_OPS_KEY}"},
            {"Authorization": f"Bearer {TEST_OPS_KEY} extra"},
            {"Authorization": TEST_OPS_KEY},
            {"Authorization": f"Bearer {TEST_OPS_KEY[:-1]}x"},
            {"Authorization": f"Bearer {TEST_OPS_KEY[:6]}"},
            {"Authorization": "Bearer wrong_key"},
        ]

        baseline_body: dict[str, Any] | None = None
        for path in ops_paths:
            for hdrs in bad_headers:
                resp = client.get(path, headers=hdrs)
                assert resp.status_code == 401
                assert resp.status_code != 403
                payload = resp.json()
                assert payload == {
                    "error": {
                        "code": "OPS_UNAUTHORIZED",
                        "message": "Operations authorization required.",
                    }
                }
                if baseline_body is None:
                    baseline_body = payload
                else:
                    assert payload == baseline_body
                assert TEST_OPS_KEY not in resp.text

        # Constant-time digest comparison must run even for missing/malformed headers.
        with patch("app.services.ops_auth.hmac.compare_digest", return_value=False) as mock_bad_cmp:
            r_missing = client.get("/api/v1/ops/dashboard")
            assert r_missing.status_code == 401
            mock_bad_cmp.assert_called_once()

        with patch("app.services.ops_auth.hmac.compare_digest", return_value=True) as mock_cmp:
            ok_resp = client.get("/api/v1/ops/dashboard", headers=_ops_headers(TEST_OPS_KEY))
            assert ok_resp.status_code == 200
            mock_cmp.assert_called_once()

        # Scheme matching is case-insensitive per HTTP Bearer spec while key comparison stays strict.
        for scheme in ("bearer", "BeArEr"):
            ok_scheme = client.get(
                "/api/v1/ops/dashboard",
                headers={"Authorization": f"{scheme} {TEST_OPS_KEY}"},
            )
            assert ok_scheme.status_code == 200

        # Customer conversation boundary continues working normally without OPS_API_KEY header.
        cust_resp = client.post("/api/v1/conversations")
        assert cust_resp.status_code == 201

    assert TEST_OPS_KEY not in caplog.text
    assert TEST_GEMINI_KEY not in caplog.text


def test_ops_dashboard_empty_populated_and_replay_accuracy(tmp_path: Path) -> None:
    """Verify SQL-derived dashboard counts on empty DB, multi-state data, failures, and replays."""
    with _build_env(tmp_path) as (app, client, _engine, session_factory):
        empty = client.get("/api/v1/ops/dashboard", headers=_ops_headers())
        assert empty.status_code == 200
        empty_data = empty.json()
        assert empty_data["total_conversations"] == 0
        assert empty_data["nonterminal_conversations"] == 0
        assert empty_data["total_cases"] == 0
        assert empty_data["total_transaction_searches"] == 0
        assert empty_data["pending_confirmations"] == 0
        assert empty_data["total_agent_events"] == 0
        assert empty_data["failed_processing_attempts"] == 0
        assert empty_data["failed_understanding_attempts"] == 0
        assert empty_data["validation_failures"] == 0

        # Conversation 1: full COMPLETED case with 1 invalidated + 1 confirmed + 1 replay of proc2.
        c1 = _run_full_case_conversation(app, client, with_draft_patch=True)

        # Conversation 2: active confirmation pending (non-terminal CONFIRMATION state).
        stub2 = QueuedStubGeminiClient(
            [
                _search_interp(merchant="CityFuel Station", amount="2450.00"),
                _exp_interp(issue_category="UNAUTHORIZED_TRANSACTION"),
            ]
        )
        app.dependency_overrides[get_gemini_client] = lambda: stub2
        conv2 = client.post("/api/v1/conversations").json()
        sess2 = conv2["session_reference"]
        m2a = client.post(
            f"/api/v1/conversations/{sess2}/messages",
            json={"role": "customer", "content": "CityFuel Station 2450 via CARD on 2026-12-12."},
        ).json()
        p2a = client.post(
            f"/api/v1/conversations/{sess2}/process", json={"message_id": m2a["id"]}
        ).json()
        client.post(
            f"/api/v1/conversations/{sess2}/transactions/select",
            json={
                "search_reference": p2a["search_reference"],
                "candidate_id": p2a["transaction_candidates"][0]["candidate_id"],
            },
        )
        m2b = client.post(
            f"/api/v1/conversations/{sess2}/messages",
            json={"role": "customer", "content": "I never authorized this CityFuel card payment."},
        ).json()
        client.post(f"/api/v1/conversations/{sess2}/process", json={"message_id": m2b["id"]})
        client.post(f"/api/v1/conversations/{sess2}/confirmation")

        # Conversation 3: validation rejection + failed Gemini understanding + orchestration failure.
        stub3 = QueuedStubGeminiClient([GeminiServiceError()])
        app.dependency_overrides[get_gemini_client] = lambda: stub3
        conv3 = client.post("/api/v1/conversations").json()
        sess3 = conv3["session_reference"]
        bad_role = client.post(
            f"/api/v1/conversations/{sess3}/messages",
            json={"role": "assistant", "content": "Spoof"},
        )
        assert bad_role.status_code == 422
        m3 = client.post(
            f"/api/v1/conversations/{sess3}/messages",
            json={"role": "customer", "content": "My FreshBasket Mart payment failed."},
        ).json()
        fail_proc = client.post(
            f"/api/v1/conversations/{sess3}/process", json={"message_id": m3["id"]}
        )
        assert fail_proc.status_code == 503

        dash = client.get("/api/v1/ops/dashboard", headers=_ops_headers())
        assert dash.status_code == 200
        d = dash.json()
        assert d["total_conversations"] == 3
        assert d["nonterminal_conversations"] == 2
        assert d["conversations_by_state"]["COMPLETED"] == 1
        assert d["conversations_by_state"]["CONFIRMATION"] == 1
        assert d["conversations_by_state"]["ISSUE_COLLECTION"] == 1
        assert d["total_cases"] == 1
        assert d["cases_by_status"]["SUBMITTED"] == 1
        assert d["confirmations_by_status"]["CONFIRMED"] == 1
        assert d["confirmations_by_status"]["INVALIDATED"] == 1
        assert d["confirmations_by_status"]["PENDING"] == 1
        assert d["pending_confirmations"] == 1
        # Only 2 actual searches (conv1 search + conv2 search), replay of proc2 did NOT add one!
        assert d["total_transaction_searches"] == 2
        assert d["total_processing_attempts"] == 5
        assert d["failed_understanding_attempts"] == 1
        assert d["failed_processing_attempts"] == 1
        assert d["active_processing_records"] == 0
        assert d["unresolved_failed_processing_records"] == 1
        assert d["unique_conversations_with_failures"] == 1
        assert d["validation_failures"] >= 1
        assert d["processing_records_by_status"]["COMPLETED"] == 4
        assert d["processing_records_by_status"]["FAILED"] == 1

        # Deliberate retry-after-failure + expired lease recovery + late worker expiry:
        # 1) Retry conv3 m3 -> succeeds cleanly; historical failures stay 1 while unresolved FAILED drops to 0.
        app.dependency_overrides[get_gemini_client] = lambda: QueuedStubGeminiClient(
            [_search_interp(merchant="FreshBasket Mart", amount="499.00")]
        )
        retry_ok = client.post(
            f"/api/v1/conversations/{sess3}/process", json={"message_id": m3["id"]}
        )
        assert retry_ok.status_code == 200

        # 2) Seed an active expired lease + late lease-expiry event on a 4th conversation.
        conv4 = client.post("/api/v1/conversations").json()
        sess4 = conv4["session_reference"]
        m4 = client.post(
            f"/api/v1/conversations/{sess4}/messages",
            json={"role": "customer", "content": "Checking lease recovery metrics."},
        ).json()
        with session_factory() as db:
            db.add(
                MessageProcessRecord(
                    conversation_id=conv4["id"],
                    message_id=m4["id"],
                    status="PROCESSING",
                    attempt_count=2,
                    lease_token="tok_expired_dummy",
                    processing_started_at=utc_now() - timedelta(minutes=2),
                    lease_expires_at=utc_now() - timedelta(seconds=10),
                )
            )
            EventService.record_event(
                db,
                conversation_id=conv4["id"],
                event_type=EventType.ORCHESTRATION_LEASE_EXPIRED,
                event_status=EventStatus.FAILED,
                error_code="ORCHESTRATION_LEASE_EXPIRED",
                output_summary="Rolled back late worker persistence",
            )
            db.commit()

        dash_after = client.get("/api/v1/ops/dashboard", headers=_ops_headers()).json()
        assert dash_after["total_conversations"] == 4
        assert dash_after["total_processing_attempts"] == 8  # conv1(2)+conv2(2)+conv3(attempt=2)+conv4(attempt=2)
        assert dash_after["failed_processing_attempts"] == 2  # 1 ORCHESTRATION_FAILED + 1 ORCHESTRATION_LEASE_EXPIRED
        assert dash_after["failed_understanding_attempts"] == 1
        assert dash_after["unresolved_failed_processing_records"] == 0
        assert dash_after["active_processing_records"] == 1
        assert dash_after["unique_conversations_with_failures"] == 2  # conv3 + conv4

        # Cross-check against actual row count in agent_events.
        with session_factory() as db:
            actual_events = db.scalars(select(AgentEvent)).all()
            assert dash_after["total_agent_events"] == len(actual_events)
            assert c1["case_reference"]


def test_ops_cases_list_filters_sorting_pagination_and_detail(tmp_path: Path) -> None:
    """Verify case pagination, search, filters, sorting, detail events, and 404 handling."""
    with _build_env(tmp_path) as (app, client, _engine, session_factory):
        empty = client.get("/api/v1/ops/cases", headers=_ops_headers())
        assert empty.status_code == 200
        assert empty.json()["items"] == []
        assert empty.json()["total"] == 0
        assert empty.json()["has_more"] is False

        c1 = _run_full_case_conversation(
            app,
            client,
            merchant="UrbanBite Kitchen",
            amount="640.00",
            issue_category="DUPLICATE_CHARGE",
            with_draft_patch=False,
        )
        c2 = _run_full_case_conversation(
            app,
            client,
            merchant="CityFuel Station",
            amount="2450.00",
            issue_category="UNAUTHORIZED_TRANSACTION",
            with_draft_patch=False,
        )

        # Backdate c1 slightly so created_from/created_to date filtering is unambiguous.
        with session_factory() as db:
            case1 = db.scalar(
                select(DisputeCase).where(DisputeCase.case_reference == c1["case_reference"])
            )
            assert case1 is not None
            case1.created_at = utc_now() - timedelta(days=5)
            db.commit()

        page1 = client.get(
            "/api/v1/ops/cases",
            params={"limit": 1, "offset": 0, "sort_by": "disputed_amount", "sort_order": "asc"},
            headers=_ops_headers(),
        )
        assert page1.status_code == 200
        p1 = page1.json()
        assert p1["total"] == 2
        assert p1["has_more"] is True
        assert p1["items"][0]["case_reference"] == c1["case_reference"]
        assert Decimal(str(p1["items"][0]["disputed_amount"])) == Decimal("640.00")

        page2 = client.get(
            "/api/v1/ops/cases",
            params={"limit": 1, "offset": 1, "sort_by": "disputed_amount", "sort_order": "asc"},
            headers=_ops_headers(),
        )
        assert page2.status_code == 200
        assert page2.json()["has_more"] is False
        assert page2.json()["items"][0]["case_reference"] == c2["case_reference"]

        by_cat = client.get(
            "/api/v1/ops/cases",
            params={"issue_category": "unauthorized_transaction"},
            headers=_ops_headers(),
        )
        assert by_cat.status_code == 200
        assert by_cat.json()["total"] == 1
        assert by_cat.json()["items"][0]["case_reference"] == c2["case_reference"]

        by_ref = client.get(
            "/api/v1/ops/cases",
            params={"case_reference": c1["case_reference"].lower()},
            headers=_ops_headers(),
        )
        assert by_ref.status_code == 200
        assert by_ref.json()["total"] == 1
        assert by_ref.json()["items"][0]["case_reference"] == c1["case_reference"]

        # LIKE wildcards must act as literals, not match-all patterns.
        wildcard = client.get(
            "/api/v1/ops/cases", params={"case_reference": "%"}, headers=_ops_headers()
        )
        assert wildcard.status_code == 200
        assert wildcard.json()["total"] == 0

        recent_only = client.get(
            "/api/v1/ops/cases",
            params={"created_from": (utc_now() - timedelta(days=1)).date().isoformat()},
            headers=_ops_headers(),
        )
        assert recent_only.status_code == 200
        assert recent_only.json()["total"] == 1
        assert recent_only.json()["items"][0]["case_reference"] == c2["case_reference"]

        bad_range = client.get(
            "/api/v1/ops/cases",
            params={"created_from": "2026-12-20", "created_to": "2026-12-01"},
            headers=_ops_headers(),
        )
        assert bad_range.status_code == 422
        assert bad_range.json()["error"]["code"] == "INVALID_OPS_QUERY"

        detail = client.get(
            f"/api/v1/ops/cases/{c2['case_reference'].lower()}", headers=_ops_headers()
        )
        assert detail.status_code == 200
        det = detail.json()
        assert det["case_reference"] == c2["case_reference"]
        assert "confirmed_content_hash" not in det
        assert det["is_simulated"] is True
        assert "simulation" in det["simulation_notice"].lower()
        assert det["session_reference"] == c2["session_reference"]
        assert det["confirmed_draft_version"] == 1
        assert det["transaction_snapshot"]["merchant"] == "CityFuel Station"
        event_types = [ev["event_type"] for ev in det["lifecycle_events"]]
        assert EventType.DISPUTE_CASE_CREATED.value in event_types

        missing = client.get("/api/v1/ops/cases/CASE-DOESNOTEXIST", headers=_ops_headers())
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "CASE_NOT_FOUND"


def test_ops_conversations_detail_events_processing_privacy_and_query_budget(
    tmp_path: Path,
) -> None:
    """Verify conversation list/detail, events, processing, zero secret leakage, and N+1 bounds."""
    with _build_env(tmp_path) as (app, client, engine, session_factory):
        c1 = _run_full_case_conversation(app, client, with_draft_patch=True)

        # Second conversation left in failure state so /processing?has_error=true has a record.
        stub2 = QueuedStubGeminiClient([GeminiServiceError()])
        app.dependency_overrides[get_gemini_client] = lambda: stub2
        conv2 = client.post("/api/v1/conversations").json()
        sess2 = conv2["session_reference"]
        m_fail = client.post(
            f"/api/v1/conversations/{sess2}/messages",
            json={"role": "customer", "content": "Help with payment."},
        ).json()
        assert (
            client.post(
                f"/api/v1/conversations/{sess2}/process", json={"message_id": m_fail["id"]}
            ).status_code
            == 503
        )

        # Collect actual secrets stored internally to verify zero leakage in ops payloads.
        with session_factory() as db:
            conf_hashes = list(db.scalars(select(DisputeConfirmation.reference_hash)).all())
            lease_tokens = [
                tok
                for tok in db.scalars(select(MessageProcessRecord.lease_token)).all()
                if tok
            ]
        assert conf_hashes
        assert lease_tokens

        sql_statements: list[str] = []

        @event.listens_for(engine, "before_cursor_execute")
        def _count_sql(conn, cursor, statement, parameters, context, executemany) -> None:
            if not statement.strip().upper().startswith("PRAGMA"):
                sql_statements.append(statement)

        try:
            sql_statements.clear()
            convs = client.get(
                "/api/v1/ops/conversations",
                params={"limit": 10, "offset": 0, "sort_by": "id", "sort_order": "asc"},
                headers=_ops_headers(),
            )
            assert convs.status_code == 200
            list_queries = len(sql_statements)
            # Count + page + message_counts + event_counts + case_refs = <= 6 queries (no N+1).
            assert list_queries <= 6

            convs_data = convs.json()
            assert convs_data["total"] == 2
            first_item = convs_data["items"][0]
            assert first_item["conversation_id"] == c1["conversation_id"]
            assert first_item["has_case"] is True
            assert first_item["case_reference"] == c1["case_reference"]
            assert first_item["message_count"] >= 4
            assert first_item["event_count"] >= 5

            filtered_state = client.get(
                "/api/v1/ops/conversations",
                params={"state": "COMPLETED"},
                headers=_ops_headers(),
            )
            assert filtered_state.status_code == 200
            assert filtered_state.json()["total"] == 1

            bad_state = client.get(
                "/api/v1/ops/conversations",
                params={"state": "NOT_A_STATE"},
                headers=_ops_headers(),
            )
            assert bad_state.status_code == 422

            sql_statements.clear()
            detail = client.get(
                f"/api/v1/ops/conversations/{c1['conversation_id']}",
                headers=_ops_headers(),
            )
            assert detail.status_code == 200
            detail_queries = len(sql_statements)
            # Bounded queries per collection stay strictly constant (no N+1).
            assert detail_queries <= 18
        finally:
            event.remove(engine, "before_cursor_execute", _count_sql)

        d_json = detail.json()
        assert d_json["session_reference"] == c1["session_reference"]
        assert d_json["current_state"] == "COMPLETED"
        assert d_json["is_terminal"] is True
        assert d_json["case"]["case_reference"] == c1["case_reference"]

        # Chronological customer/assistant distinction preserved.
        roles = [m["role"] for m in d_json["messages"]]
        assert "customer" in roles and "assistant" in roles
        msg_times = [m["created_at"] for m in d_json["messages"]]
        assert msg_times == sorted(msg_times)

        # Draft version history shows superseded v1 and active/ready v2 without content_hash.
        assert [dr["draft_version"] for dr in d_json["draft_history"]] == [1, 2]
        assert d_json["draft_history"][0]["status"] == "SUPERSEDED"
        assert d_json["draft_history"][1]["status"] == "READY_FOR_REVIEW"
        for dr in d_json["draft_history"]:
            assert "content_hash" not in dr

        # Confirmations show INVALIDATED then CONFIRMED without raw ref or digest hashes.
        conf_statuses = [cf["status"] for cf in d_json["confirmations"]]
        assert conf_statuses == ["INVALIDATED", "CONFIRMED"]
        for cf in d_json["confirmations"]:
            assert "reference_hash" not in cf
            assert "draft_content_hash" not in cf
            assert "confirmation_reference" not in cf

        # Processing records omit lease_token and response_payload.
        assert len(d_json["processing_records"]) == 2
        for pr in d_json["processing_records"]:
            assert "lease_token" not in pr
            assert "response_payload" not in pr
            assert pr["message_reference"] == f"msg_{pr['message_id']}"

        # Verify zero secret leakage across detail response.
        raw_detail_text = detail.text
        for secret_val in [
            TEST_OPS_KEY,
            TEST_GEMINI_KEY,
            c1["confirm_ref"],
            c1["invalidated_ref"],
            *conf_hashes,
            *lease_tokens,
        ]:
            assert secret_val and secret_val not in raw_detail_text

        # Unknown conversation -> 404.
        assert (
            client.get("/api/v1/ops/conversations/99999", headers=_ops_headers()).status_code
            == 404
        )

        # Event timeline filtering + pagination.
        ev_filtered = client.get(
            f"/api/v1/ops/conversations/{c1['conversation_id']}/events",
            params={"event_type": "STATE_TRANSITION", "limit": 2, "offset": 0},
            headers=_ops_headers(),
        )
        assert ev_filtered.status_code == 200
        ev_data = ev_filtered.json()
        assert ev_data["total"] >= 3
        assert len(ev_data["items"]) == 2
        assert ev_data["has_more"] is True
        assert all(item["event_type"] == "STATE_TRANSITION" for item in ev_data["items"])

        assert (
            client.get(
                f"/api/v1/ops/conversations/{c1['conversation_id']}/events",
                params={"event_type": "INVALID_EVENT"},
                headers=_ops_headers(),
            ).status_code
            == 422
        )

        # Processing list + error filtering.
        proc_err = client.get(
            "/api/v1/ops/processing",
            params={"has_error": True},
            headers=_ops_headers(),
        )
        assert proc_err.status_code == 200
        pe = proc_err.json()
        assert pe["total"] == 1
        assert pe["items"][0]["status"] == "FAILED"
        assert pe["items"][0]["error_code"] == "GEMINI_SERVICE_UNAVAILABLE"
        assert pe["items"][0]["session_reference"] == sess2
        for secret_val in [*lease_tokens, TEST_OPS_KEY, TEST_GEMINI_KEY]:
            assert secret_val not in proc_err.text


def test_ops_routes_are_strictly_read_only_and_openapi_documented(tmp_path: Path) -> None:
    """Ensure all /api/v1/ops endpoints reject write verbs and document HTTPBearer auth."""
    with _build_env(tmp_path, seed=False) as (_app, client, _engine, _sf):
        ops_targets = (
            "/api/v1/ops/dashboard",
            "/api/v1/ops/cases",
            "/api/v1/ops/cases/CASE-1",
            "/api/v1/ops/conversations",
            "/api/v1/ops/conversations/1",
            "/api/v1/ops/conversations/1/events",
            "/api/v1/ops/events",
            "/api/v1/ops/processing",
        )
        for target in ops_targets:
            for verb in ("POST", "PUT", "PATCH", "DELETE"):
                resp = client.request(verb, target, headers=_ops_headers())
                assert resp.status_code == 405

        openapi = client.get("/openapi.json")
        assert openapi.status_code == 200
        spec = openapi.json()
        assert "HTTPBearer" in spec.get("components", {}).get("securitySchemes", {})
        ops_spec_paths = {
            path: methods
            for path, methods in spec.get("paths", {}).items()
            if path.startswith("/api/v1/ops")
        }
        assert len(ops_spec_paths) == 8
        for path, methods in ops_spec_paths.items():
            assert list(methods.keys()) == ["get"], f"{path} exposed non-GET methods: {methods}"
            assert {"HTTPBearer": []} in methods["get"].get("security", [])


def test_ops_adversarial_recursive_privacy_redaction_and_unicode_evasion(
    tmp_path: Path,
) -> None:
    """Verify recursive redaction across nested objects and Unicode/punctuation secret evasion."""
    with _build_env(tmp_path) as (app, client, _engine, session_factory):
        c1 = _run_full_case_conversation(app, client, with_draft_patch=False)
        conv_id = c1["conversation_id"]
        case_ref = c1["case_reference"]

        adv_secrets = {
            "card_endash": "4111\u20131111\u20131111\u20131111",
            "card_fullwidth": "\uff14\uff11\uff11\uff11.\uff12\uff12\uff12\uff12.\uff13\uff13\uff13\uff13.\uff14\uff14\uff14\uff14",
            "card_zw": "5500\u200b-\u200b0000-0000-0004",
            "otp_dotted": "My O.T.P. code is: 482910",
            "otp_spaced": "OTP -> 9 1 8 2 7 3",
            "pin_dotted": "U.P.I. P.I.N. = 4321",
            "mpin": "m-pin: 9876",
            "cvv_dotted": "C.V.V. no.: 842",
            "pwd": 'pass-word -> "Hunter2Secret!"',
            "db_sqlite": "sqlite:///./backend/data/private_secret.db",
            "db_pg": "postgresql+psycopg://opsuser:pgSecret99@db.internal:5432/prod",
            "bearer": "Bearer live_bearer_secret_token_998877",
            "traceback": 'Traceback (most recent call last):\n  File "D:/app/secret.py", line 42, in run\nRuntimeError: boom',
            "ops_key": TEST_OPS_KEY,
            "gem_key": TEST_GEMINI_KEY,
        }

        with session_factory() as db:
            conv = db.scalar(select(Conversation).where(Conversation.id == conv_id))
            assert conv is not None
            db.add(
                Message(
                    conversation_id=conv_id,
                    role="customer",
                    content=f"Adversarial customer note: {adv_secrets['card_endash']} and {adv_secrets['otp_dotted']}",
                )
            )
            db.add(
                Message(
                    conversation_id=conv_id,
                    role="assistant",
                    content=f"Assistant debug leak: {adv_secrets['pin_dotted']} uri={adv_secrets['db_sqlite']} {adv_secrets['bearer']}",
                )
            )

            ctx = db.scalar(
                select(ConversationContext).where(ConversationContext.conversation_id == conv_id)
            )
            assert ctx is not None
            ctx.description = f"Desc {adv_secrets['card_fullwidth']} {adv_secrets['cvv_dotted']}"
            ctx.field_provenance = {
                "merchant": {
                    "nested": [{"note": adv_secrets["pwd"]}, {"raw_key": adv_secrets["ops_key"]}],
                    "db": adv_secrets["db_pg"],
                }
            }
            ctx.fields_requiring_clarification = [f"check {adv_secrets['mpin']}"]

            cand = db.scalar(
                select(TransactionCandidate).where(
                    TransactionCandidate.conversation_id == conv_id
                )
            )
            assert cand is not None
            cand.match_reasons = [
                f"Match reason with {adv_secrets['card_zw']} and {adv_secrets['otp_spaced']}"
            ]

            draft = db.scalar(
                select(DisputeDraft).where(DisputeDraft.conversation_id == conv_id)
            )
            assert draft is not None
            draft.structured_summary = f"Summary {adv_secrets['gem_key']} {adv_secrets['traceback']}"
            draft.field_provenance = {"deep": [{"arr": [adv_secrets["card_endash"], adv_secrets["bearer"]]}]}
            draft.transaction_snapshot = {
                **(draft.transaction_snapshot or {}),
                "description": f"Tx desc {adv_secrets['cvv_dotted']} keeps SYN-TXN-1003",
            }

            case = db.scalar(
                select(DisputeCase).where(DisputeCase.case_reference == case_ref)
            )
            assert case is not None
            case.explanation = f"Case explanation {adv_secrets['pin_dotted']} paid 640 INR."
            case.structured_summary = adv_secrets["db_pg"]
            case.requested_resolution = adv_secrets["traceback"]

            ev = db.scalar(select(AgentEvent).where(AgentEvent.conversation_id == conv_id))
            assert ev is not None
            ev.input_summary = f"Event in {adv_secrets['bearer']}"
            ev.output_summary = f"Event out {adv_secrets['db_sqlite']} {adv_secrets['otp_dotted']}"

            proc = db.scalar(
                select(MessageProcessRecord).where(
                    MessageProcessRecord.conversation_id == conv_id
                )
            )
            assert proc is not None
            proc.error_code = adv_secrets["ops_key"]
            db.commit()

        responses = [
            client.get("/api/v1/ops/cases", headers=_ops_headers()),
            client.get(f"/api/v1/ops/cases/{case_ref}", headers=_ops_headers()),
            client.get("/api/v1/ops/conversations", headers=_ops_headers()),
            client.get(f"/api/v1/ops/conversations/{conv_id}", headers=_ops_headers()),
            client.get(f"/api/v1/ops/conversations/{conv_id}/events", headers=_ops_headers()),
            client.get("/api/v1/ops/processing", headers=_ops_headers()),
        ]
        # Check raw HTTP responses do not expose unredacted secrets, URIs, keys, or tracebacks.
        # Full obfuscated credential strings are checked across every response body; short numeric
        # tokens (e.g. '9876', '4321', '4111', '5500', '482910', '842') are asserted directly on
        # the serialized target fields below so ISO-8601 microsecond timestamps (e.g. '.909876Z')
        # or random hex references cannot cause nondeterministic substring collisions.
        sensitive_needles = [
            "4111-1111",
            adv_secrets["card_endash"],
            "4111.2222",
            adv_secrets["card_fullwidth"],
            "5500-0000",
            adv_secrets["card_zw"],
            adv_secrets["otp_dotted"],
            "9 1 8 2 7 3",
            adv_secrets["pin_dotted"],
            adv_secrets["mpin"],
            "C.V.V. no.: 842",
            "Hunter2Secret",
            "private_secret.db",
            "pgSecret99",
            "live_bearer_secret_token_998877",
            "most recent call last",
            "secret.py",
            TEST_OPS_KEY,
            TEST_GEMINI_KEY,
        ]
        for r in responses:
            assert r.status_code == 200
            body_text = r.text
            for needle in sensitive_needles:
                assert needle not in body_text, f"Leaked '{needle}' in {r.request.url}: {body_text}"

        # Assert exact targeted field-level redaction across every injected model/field.
        case_det_json = responses[1].json()
        assert "4321" not in case_det_json["explanation"]
        assert "[REDACTED]" in case_det_json["explanation"]
        assert "pgSecret99" not in (case_det_json["structured_summary"] or "")
        assert "[REDACTED_DB_URL]" in (case_det_json["structured_summary"] or "")
        assert "secret.py" not in (case_det_json["requested_resolution"] or "")

        conv_det_json = responses[3].json()
        customer_adv_msg = next(
            m["content"] for m in conv_det_json["messages"] if "Adversarial customer note" in m["content"]
        )
        assert "4111" not in customer_adv_msg
        assert "482910" not in customer_adv_msg
        assert "[REDACTED]" in customer_adv_msg

        assistant_adv_msg = next(
            m["content"] for m in conv_det_json["messages"] if "Assistant debug leak" in m["content"]
        )
        assert "4321" not in assistant_adv_msg
        assert "[REDACTED]" in assistant_adv_msg
        assert "[REDACTED_DB_URL]" in assistant_adv_msg

        ctx_json = conv_det_json["extracted_context"]
        assert "4111" not in (ctx_json["description"] or "")
        assert "4444" not in (ctx_json["description"] or "")
        assert "842" not in (ctx_json["description"] or "")
        assert "[REDACTED]" in (ctx_json["description"] or "")
        assert "Hunter2Secret" not in repr(ctx_json["field_provenance"])
        assert TEST_OPS_KEY not in repr(ctx_json["field_provenance"])
        assert "pgSecret99" not in repr(ctx_json["field_provenance"])
        assert ctx_json["fields_requiring_clarification"] == ["check [REDACTED]"]
        assert "9876" not in repr(ctx_json["fields_requiring_clarification"])

        cand_reasons_text = repr(conv_det_json["transaction_candidates"][0]["match_reasons"])
        assert "5500" not in cand_reasons_text
        assert "9 1 8 2 7 3" not in cand_reasons_text
        assert "[REDACTED]" in cand_reasons_text

        draft_json = conv_det_json["draft_history"][0]
        assert TEST_GEMINI_KEY not in (draft_json["structured_summary"] or "")
        assert "secret.py" not in (draft_json["structured_summary"] or "")
        assert "4111" not in repr(draft_json["field_provenance"])
        assert "842" not in (draft_json["transaction_snapshot"]["description"] or "")

        ev_list_json = responses[4].json()
        assert ev_list_json["items"]
        first_ev_detail = conv_det_json["events"][0]
        first_ev_list = ev_list_json["items"][0]
        for ev_item in (first_ev_detail, first_ev_list):
            assert "482910" not in (ev_item["output_summary"] or "")
            assert "private_secret.db" not in (ev_item["output_summary"] or "")
            assert "[REDACTED_DB_URL]" in (ev_item["output_summary"] or "")
            assert "[REDACTED]" in (ev_item["output_summary"] or "")

        proc_list_json = responses[5].json()
        assert any(item["error_code"] == "[REDACTED]" for item in proc_list_json["items"])
        assert all(TEST_OPS_KEY not in (item["error_code"] or "") for item in proc_list_json["items"])
        assert conv_det_json["processing_records"][0]["error_code"] == "[REDACTED]"

        # Ordinary non-sensitive banking text and reference IDs remain preserved cleanly.
        conv_detail_text = responses[3].text
        assert "SYN-TXN-" in conv_detail_text
        assert "640" in responses[1].text


def test_ops_detail_bounded_pagination_and_strict_read_only_db_snapshot(
    tmp_path: Path,
) -> None:
    """Verify bounded detail pagination and zero DB side-effects across every ops GET endpoint."""
    with _build_env(tmp_path) as (app, client, _engine, session_factory):
        c1 = _run_full_case_conversation(app, client, with_draft_patch=False)
        conv_id = c1["conversation_id"]
        case_ref = c1["case_reference"]

        # Seed extra messages and events so pagination bounds are exercised directly.
        with session_factory() as db:
            for idx in range(12):
                db.add(
                    Message(
                        conversation_id=conv_id,
                        role="customer" if idx % 2 == 0 else "assistant",
                        content=f"Paged audit message #{idx}",
                    )
                )
                EventService.record_event(
                    db,
                    conversation_id=conv_id,
                    event_type=EventType.CONTEXT_UPDATED,
                    event_status=EventStatus.SUCCESS,
                    output_summary=f"Paged audit event #{idx}",
                )
            db.commit()

        paged = client.get(
            f"/api/v1/ops/conversations/{conv_id}",
            params={
                "message_limit": 3,
                "message_offset": 2,
                "event_limit": 4,
                "event_offset": 1,
            },
            headers=_ops_headers(),
        )
        assert paged.status_code == 200
        pj = paged.json()
        assert len(pj["messages"]) == 3
        assert pj["messages_total"] >= 16
        assert pj["messages_limit"] == 3
        assert pj["messages_offset"] == 2
        assert pj["messages_has_more"] is True
        assert len(pj["events"]) == 4
        assert pj["events_total"] >= 20
        assert pj["events_limit"] == 4
        assert pj["events_offset"] == 1
        assert pj["events_has_more"] is True

        # Reject out-of-range pagination bounds cleanly.
        assert (
            client.get(
                f"/api/v1/ops/conversations/{conv_id}",
                params={"message_limit": 501},
                headers=_ops_headers(),
            ).status_code
            == 422
        )
        assert (
            client.get(
                f"/api/v1/ops/conversations/{conv_id}",
                params={"event_offset": -1},
                headers=_ops_headers(),
            ).status_code
            == 422
        )

        # Snapshot EVERY domain/observability table before & after all ops GET requests.
        def _snapshot_all_tables() -> dict[str, list[tuple[Any, ...]]]:
            with session_factory() as db:
                models: tuple[Any, ...] = (
                    Conversation,
                    ConversationContext,
                    Message,
                    Transaction,
                    TransactionCandidate,
                    DisputeDraft,
                    DisputeConfirmation,
                    DisputeCase,
                    AgentEvent,
                    MessageProcessRecord,
                )
                snap: dict[str, list[tuple[Any, ...]]] = {}
                for model in models:
                    cols = [col.name for col in model.__table__.columns]
                    rows = db.scalars(select(model).order_by(model.id.asc())).all()
                    snap[model.__tablename__] = [
                        tuple(getattr(row, c) for c in cols) for row in rows
                    ]
                return snap

        before_snapshot = _snapshot_all_tables()
        for url in (
            "/api/v1/ops/dashboard",
            "/api/v1/ops/cases",
            f"/api/v1/ops/cases/{case_ref}",
            "/api/v1/ops/conversations",
            f"/api/v1/ops/conversations/{conv_id}",
            f"/api/v1/ops/conversations/{conv_id}/events",
            "/api/v1/ops/events",
            "/api/v1/ops/processing",
        ):
            res = client.get(url, headers=_ops_headers())
            assert res.status_code == 200
        after_snapshot = _snapshot_all_tables()
        assert before_snapshot == after_snapshot


def test_ops_global_events_auth_filters_pagination_ordering_and_redaction(
    tmp_path: Path,
) -> None:
    """Verify GET /api/v1/ops/events auth, filters, pagination, ordering, N+1 guard, and privacy."""
    # 1. Fail closed with 503 when OPS_API_KEY is missing.
    with _build_env(tmp_path / "unconfigured", ops_api_key=None, seed=False) as (_app, client, _eng, _sf):
        res_unconf = client.get("/api/v1/ops/events", headers=_ops_headers())
        assert res_unconf.status_code == 503
        assert res_unconf.json()["error"]["code"] == "OPS_NOT_CONFIGURED"

    # 2. Missing / invalid Bearer returns uniform 401; empty event table returns empty list.
    with _build_env(tmp_path / "configured", seed=True) as (app, client, engine, session_factory):
        for bad_hdr in (None, {}, {"Authorization": "Bearer wrong-ops-key"}, {"Authorization": "Basic abc"}):
            res_auth = client.get("/api/v1/ops/events", headers=bad_hdr)
            assert res_auth.status_code == 401
            assert res_auth.json()["error"]["code"] == "OPS_UNAUTHORIZED"

        empty_res = client.get("/api/v1/ops/events", headers=_ops_headers())
        assert empty_res.status_code == 200
        assert empty_res.json() == {
            "items": [],
            "total": 0,
            "limit": 100,
            "offset": 0,
            "has_more": False,
        }

        # Seed two conversations with multiple events sharing identical timestamps plus adversarial secrets.
        c1_resp = client.post("/api/v1/conversations")
        c2_resp = client.post("/api/v1/conversations")
        assert c1_resp.status_code == 201 and c2_resp.status_code == 201
        c1_id = c1_resp.json()["id"]
        c2_id = c2_resp.json()["id"]
        c1_sess = c1_resp.json()["session_reference"]
        c2_sess = c2_resp.json()["session_reference"]

        shared_ts = utc_now()
        older_ts = shared_ts - timedelta(days=3)
        newer_ts = shared_ts - timedelta(hours=2)

        with session_factory() as db:
            db.add_all(
                [
                    AgentEvent(
                        conversation_id=c1_id,
                        event_type=EventType.UNDERSTANDING_FAILED.value,
                        event_status=EventStatus.FAILED.value,
                        input_summary="O.T.P. code is: 482910 | 4111\u20131111\u20131111\u20131111",
                        output_summary=json.dumps(
                            {
                                "nested": [
                                    {"pin": "U.P.I. P.I.N. = 4321", "mpin": "m-pin: 9876"},
                                    {"cvv": "C.V.V. no.: 842", "pwd": 'pass-word -> "Hunter2Secret!"'},
                                    {
                                        "card": "\uff14\uff11\uff11\uff11.\uff12\uff12\uff12\uff12.\uff13\uff13\uff13\uff13.\uff14\uff14\uff14\uff14",
                                        "zw": "5500\u200b-\u200b0000-0000-0004",
                                        "bearer": "Bearer live_bearer_secret_token_998877",
                                        "db": "postgresql+psycopg://ops:pgSecret99@db.local:5432/ops",
                                        "key": TEST_OPS_KEY,
                                        "gem": TEST_GEMINI_KEY,
                                    },
                                ]
                            }
                        ),
                        error_code=f"ERR_{TEST_OPS_KEY}_Bearer live_bearer_secret_token_998877",
                        duration_ms=250,
                        created_at=shared_ts,
                    ),
                    AgentEvent(
                        conversation_id=c2_id,
                        event_type=EventType.STATE_TRANSITION.value,
                        event_status=EventStatus.SUCCESS.value,
                        input_summary="from=GREETING, to=ISSUE_COLLECTION",
                        output_summary="Customer message started collection",
                        error_code=None,
                        duration_ms=12,
                        created_at=shared_ts,
                    ),
                    AgentEvent(
                        conversation_id=c1_id,
                        event_type=EventType.MESSAGE_RECEIVED.value,
                        event_status=EventStatus.SUCCESS.value,
                        input_summary="Historical message summary",
                        output_summary="Persisted customer message",
                        error_code=None,
                        duration_ms=5,
                        created_at=older_ts,
                    ),
                    AgentEvent(
                        conversation_id=c2_id,
                        event_type=EventType.VALIDATION_FAILED.value,
                        event_status=EventStatus.FAILED.value,
                        input_summary='Traceback (most recent call last):\n  File "secret.py", line 10',
                        output_summary="sqlite:///./backend/data/private_secret.db",
                        error_code="VALIDATION_ERROR",
                        duration_ms=8,
                        created_at=newer_ts,
                    ),
                ]
            )
            db.commit()

        # Verify zero N+1 queries and deterministic ordering (created_at DESC, id DESC for identical timestamps).
        sql_count = 0

        def _count_sql(
            _conn: Any, _cur: Any, _stmt: str, _params: Any, _ctx: Any, _many: bool
        ) -> None:
            nonlocal sql_count
            sql_count += 1

        event.listen(engine, "before_cursor_execute", _count_sql)
        try:
            all_res = client.get("/api/v1/ops/events", headers=_ops_headers())
        finally:
            event.remove(engine, "before_cursor_execute", _count_sql)

        assert all_res.status_code == 200
        assert sql_count <= 3
        all_data = all_res.json()
        assert all_data["total"] == 6  # 2 CONVERSATION_CREATED + 4 seeded events
        assert all_data["limit"] == 100
        assert all_data["offset"] == 0
        assert all_data["has_more"] is False

        # Validate schema hygiene: no internal hashes, lease tokens, account_id, or payloads.
        allowed_item_keys = {
            "event_id",
            "conversation_id",
            "session_reference",
            "event_type",
            "event_status",
            "input_summary",
            "output_summary",
            "error_code",
            "duration_ms",
            "created_at",
        }
        for item in all_data["items"]:
            assert set(item.keys()) == allowed_item_keys
            assert item["session_reference"] in {c1_sess, c2_sess}

        # Verify identical-timestamp tie-breaking (id DESC) puts second shared_ts row ahead of first.
        shared_items = [
            it
            for it in all_data["items"]
            if it["event_type"] in {"STATE_TRANSITION", "UNDERSTANDING_FAILED"}
        ]
        assert len(shared_items) == 2
        assert shared_items[0]["event_type"] == "STATE_TRANSITION"
        assert shared_items[1]["event_type"] == "UNDERSTANDING_FAILED"
        assert shared_items[0]["event_id"] > shared_items[1]["event_id"]

        # Verify redaction across event summaries, nested JSON metadata, Unicode/zero-width evasion, and error_code.
        raw_body = all_res.text
        for secret_needle in (
            "Hunter2Secret",
            "private_secret.db",
            "pgSecret99",
            "live_bearer_secret_token_998877",
            "most recent call last",
            "secret.py",
            TEST_OPS_KEY,
            TEST_GEMINI_KEY,
            "content_hash",
            "reference_hash",
            "lease_token",
        ):
            assert secret_needle not in raw_body

        adv_item = shared_items[1]
        assert "482910" not in (adv_item["input_summary"] or "")
        assert "4111" not in (adv_item["input_summary"] or "")
        assert "[REDACTED]" in (adv_item["input_summary"] or "")
        for short_digit in ("4321", "9876", "842", "4111", "4444", "5500"):
            assert short_digit not in (adv_item["output_summary"] or "")
        assert "[REDACTED]" in (adv_item["output_summary"] or "")
        assert "[REDACTED_DB_URL]" in (adv_item["output_summary"] or "")
        assert TEST_OPS_KEY not in (adv_item["error_code"] or "")
        assert "live_bearer_secret_token_998877" not in (adv_item["error_code"] or "")

        # Verify filters: event_type, event_status, conversation_id, created_from/created_to.
        f_type = client.get(
            "/api/v1/ops/events",
            params={"event_type": "understanding_failed"},
            headers=_ops_headers(),
        )
        assert f_type.status_code == 200
        assert f_type.json()["total"] == 1
        assert f_type.json()["items"][0]["conversation_id"] == c1_id

        f_status = client.get(
            "/api/v1/ops/events",
            params={"event_status": "failed"},
            headers=_ops_headers(),
        )
        assert f_status.status_code == 200
        assert f_status.json()["total"] == 2
        assert all(it["event_status"] == "FAILED" for it in f_status.json()["items"])

        f_conv = client.get(
            "/api/v1/ops/events",
            params={"conversation_id": c2_id},
            headers=_ops_headers(),
        )
        assert f_conv.status_code == 200
        assert f_conv.json()["total"] == 3
        assert all(it["conversation_id"] == c2_id for it in f_conv.json()["items"])

        window_start = (shared_ts - timedelta(hours=3)).isoformat()
        window_end = (shared_ts + timedelta(minutes=5)).isoformat()
        f_date = client.get(
            "/api/v1/ops/events",
            params={"created_from": window_start, "created_to": window_end},
            headers=_ops_headers(),
        )
        assert f_date.status_code == 200
        assert f_date.json()["total"] == 5  # Excludes older_ts (-3 days)

        # Pagination & has_more check.
        p1 = client.get(
            "/api/v1/ops/events",
            params={"limit": 2, "offset": 0},
            headers=_ops_headers(),
        )
        p2 = client.get(
            "/api/v1/ops/events",
            params={"limit": 2, "offset": 4},
            headers=_ops_headers(),
        )
        assert p1.status_code == 200 and p2.status_code == 200
        assert len(p1.json()["items"]) == 2
        assert p1.json()["has_more"] is True
        assert len(p2.json()["items"]) == 2
        assert p2.json()["has_more"] is False

        # Validation error rejection (422).
        for bad_params in (
            {"limit": 0},
            {"limit": 201},
            {"offset": -1},
            {"conversation_id": 0},
            {"event_type": "NOT_A_REAL_EVENT"},
            {"event_status": "PENDING"},
            {"created_from": "2026-12-18", "created_to": "2026-12-17"},
            {"created_from": "not-a-date"},
        ):
            bad_res = client.get("/api/v1/ops/events", params=bad_params, headers=_ops_headers())
            assert bad_res.status_code == 422, f"Expected 422 for {bad_params}, got {bad_res.status_code}"

        # Existing conversation-scoped event detail & processing endpoints remain intact.
        conv_ev = client.get(
            f"/api/v1/ops/conversations/{c1_id}/events",
            headers=_ops_headers(),
        )
        assert conv_ev.status_code == 200
        assert conv_ev.json()["conversation_id"] == c1_id
        proc_res = client.get("/api/v1/ops/processing", headers=_ops_headers())
        assert proc_res.status_code == 200
        assert proc_res.json()["total"] == 0
