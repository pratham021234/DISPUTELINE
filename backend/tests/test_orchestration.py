from __future__ import annotations

import json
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
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.database import create_db_engine, create_session_factory, init_db
from app.main import create_app
from app.models import (
    AgentEvent,
    Conversation,
    ConversationContext,
    DisputeCase,
    DisputeDraft,
    Message,
    MessageProcessRecord,
    TransactionCandidate,
)
from app.seed.seed_demo_data import seed_demo_data
from app.services.conversation_service import ConversationService
from app.services.conversation_state_machine import ConversationState
from app.services.exceptions import (
    GeminiConfigurationError,
    GeminiServiceError,
    GeminiTimeoutError,
)
from app.services.gemini_client import get_gemini_client
from app.services.message_service import MessageService
from app.services.transaction_search_service import TransactionSearchService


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
def _orch_client(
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
        ),
        db_engine=db_engine,
    )
    app.dependency_overrides[get_gemini_client] = lambda: stub
    with TestClient(app) as client:
        yield client


def _send_and_process(
    client: TestClient,
    session_ref: str,
    text: str,
) -> dict[str, Any]:
    msg = client.post(
        f"/api/v1/conversations/{session_ref}/messages",
        json={"role": "customer", "content": text},
    )
    assert msg.status_code == 201
    msg_id = msg.json()["id"]
    proc = client.post(
        f"/api/v1/conversations/{session_ref}/process",
        json={"message_id": msg_id},
    )
    assert proc.status_code == 200
    return proc.json()


def test_complete_initial_message_triggers_search_and_selection_flow(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient(
        [
            _interp_json(
                issue_category="DUPLICATE_CHARGE",
                merchant="UrbanBite Kitchen",
                amount="640.00",
                currency="INR",
                transaction_date="2026-12-12",
                payment_method="UPI",
                issue_summary="Customer reported duplicate UPI charges of 640.00 at UrbanBite Kitchen on 2026-12-12.",
            )
        ]
    )
    with _orch_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]
        result = _send_and_process(
            client,
            session_ref,
            "I was charged twice 640 at UrbanBite Kitchen via UPI on 2026-12-12.",
        )

        assert result["current_state"] == "TRANSACTION_SELECTION"
        assert result["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
        assert result["requires_customer_action"] is True
        assert result["search_reference"].startswith("srch_")
        assert len(result["transaction_candidates"]) == 2
        assert result["assistant_message"]["role"] == "assistant"
        assert result["interpretation_summary"]["issue_category"] == "DUPLICATE_CHARGE"
        assert result["interpretation_summary"]["context_version"] == 1

        # Only explicit customer selection transitions to EXPLANATION_COLLECTION.
        chosen = result["transaction_candidates"][0]
        sel = client.post(
            f"/api/v1/conversations/{session_ref}/transactions/select",
            json={
                "search_reference": result["search_reference"],
                "candidate_id": chosen["candidate_id"],
            },
        )
        assert sel.status_code == 200
        assert sel.json()["current_state"] == "EXPLANATION_COLLECTION"

        # Verify no draft or case was created.
        session_factory = create_session_factory(temp_db_engine)
        with session_factory() as verify:
            assert verify.scalars(select(DisputeDraft)).all() == []
            assert verify.scalars(select(DisputeCase)).all() == []


def test_multi_turn_clarification_merges_context_preserves_issue_and_finds_candidates(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient(
        [
            # Turn 1: Missing merchant, amount, date -> insufficient criteria -> clarification
            _interp_json(
                issue_category="FAILED_DEBIT",
                merchant=None,
                amount=None,
                transaction_date=None,
                payment_method=None,
                issue_summary="Customer reported a failed payment where money was deducted.",
                missing_fields=["merchant", "amount"],
                suggested_question="Could you tell me approximately how much was deducted and which merchant you paid?",
                requires_clarification=True,
            ),
            # Turn 2: Supplies amount only (not enough to pinpoint if they haven't named merchant yet, or wait:
            # 640.00 alone matches UrbanBite Kitchen! Let's test supplying payment_method=UPI first? No,
            # let's test Turn 2 missing amount -> only payment_method="UPI" -> still insufficient!)
            _interp_json(
                issue_category="UNKNOWN",
                payment_method="UPI",
                issue_summary="Customer clarified the payment method was UPI.",
                missing_fields=["merchant", "amount", "issue_details"],
                suggested_question="Which merchant did you pay via UPI and approximately how much?",
                requires_clarification=True,
            ),
            # Turn 3: Supplies amount=640.00 (nulls for merchant/payment_method/issue_category must NOT overwrite!)
            _interp_json(
                issue_category="UNKNOWN",
                merchant="UrbanBite Kitchen",
                amount="640.00",
                issue_summary="Customer provided merchant UrbanBite Kitchen and amount 640.00.",
                missing_fields=[],
                requires_clarification=False,
            ),
        ]
    )
    with _orch_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]

        # Turn 1
        r1 = _send_and_process(client, session_ref, "My payment failed but money was deducted.")
        assert r1["current_state"] == "ISSUE_COLLECTION"
        assert r1["response_type"] == "CLARIFICATION_REQUIRED"
        assert r1["transaction_candidates"] == []
        assert r1["interpretation_summary"]["issue_category"] == "FAILED_DEBIT"
        assert r1["interpretation_summary"]["context_version"] == 1

        # Turn 2 (payment_method only -> still insufficient; no search triggered!)
        r2 = _send_and_process(client, session_ref, "I paid using UPI.")
        assert r2["current_state"] == "ISSUE_COLLECTION"
        assert r2["response_type"] == "CLARIFICATION_REQUIRED"
        assert r2["interpretation_summary"]["issue_category"] == "FAILED_DEBIT"
        assert r2["interpretation_summary"]["extracted_payment_method"] == "UPI"
        assert r2["interpretation_summary"]["context_version"] == 2

        session_factory = create_session_factory(temp_db_engine)
        with session_factory() as check_no_search:
            assert check_no_search.scalars(select(TransactionCandidate)).all() == []

        # Turn 3 (adds merchant + amount; reuses UPI + FAILED_DEBIT from prior turns!)
        r3 = _send_and_process(client, session_ref, "It was 640 at UrbanBite Kitchen.")
        assert r3["current_state"] == "TRANSACTION_SELECTION"
        assert r3["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
        assert r3["interpretation_summary"]["issue_category"] == "FAILED_DEBIT"
        assert r3["interpretation_summary"]["extracted_payment_method"] == "UPI"
        assert r3["interpretation_summary"]["extracted_merchant"] == "UrbanBite Kitchen"
        assert Decimal(str(r3["interpretation_summary"]["extracted_amount"])) == Decimal("640.00")
        assert r3["interpretation_summary"]["context_version"] == 3
        assert len(r3["transaction_candidates"]) == 2

        # Verify provenance and non-duplication of customer messages
        with session_factory() as verify:
            conv = ConversationService.get_owned_conversation(verify, session_ref)
            assert conv.context is not None
            prov = conv.context.field_provenance
            assert prov["issue_category"]["status"] == "EXTRACTED"
            assert prov["payment_method"]["status"] == "EXTRACTED"
            assert prov["merchant"]["status"] == "EXTRACTED"
            assert prov["amount"]["status"] == "EXTRACTED"
            roles = [m.role for m in conv.messages]
            assert roles == ["customer", "assistant", "customer", "assistant", "customer", "assistant"]


def test_context_correction_conflict_resolution_and_no_match_recovery(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient(
        [
            # Turn 1: Unmatched merchant + wrong amount -> triggers search -> NO_TRANSACTIONS_FOUND
            _interp_json(
                issue_category="INCORRECT_AMOUNT",
                merchant="WrongStoreXYZ",
                amount="9999.00",
                payment_method="UPI",
                issue_summary="Customer reported wrong charge of 9999 at WrongStoreXYZ.",
            ),
            # Turn 2: Correction cue on merchant and amount -> updates & succeeds!
            _interp_json(
                issue_category="UNKNOWN",
                merchant="UrbanBite Kitchen",
                amount="640.00",
                issue_summary="Customer corrected merchant to UrbanBite Kitchen and amount to 640.00.",
            ),
        ]
    )
    with _orch_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]

        r1 = _send_and_process(client, session_ref, "WrongStoreXYZ charged me 9999 via UPI.")
        assert r1["current_state"] == "ISSUE_COLLECTION"
        assert r1["response_type"] == "NO_TRANSACTIONS_FOUND"
        assert r1["transaction_candidates"] == []
        assert r1["interpretation_summary"]["extracted_merchant"] == "WrongStoreXYZ"

        # Turn 2: Corrects merchant & amount; payment_method UPI & issue_category preserved -> search succeeds!
        r2 = _send_and_process(
            client,
            session_ref,
            "Sorry, actually I meant UrbanBite Kitchen for 640.",
        )
        assert r2["current_state"] == "TRANSACTION_SELECTION"
        assert r2["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
        assert Decimal(str(r2["interpretation_summary"]["extracted_amount"])) == Decimal("640.00")
        assert r2["interpretation_summary"]["extracted_merchant"] == "UrbanBite Kitchen"
        assert r2["interpretation_summary"]["extracted_payment_method"] == "UPI"

        session_factory = create_session_factory(temp_db_engine)
        with session_factory() as verify:
            conv = ConversationService.get_owned_conversation(verify, session_ref)
            assert conv.context is not None
            assert conv.context.field_provenance["amount"]["status"] == "CORRECTED"
            assert conv.context.field_provenance["amount"]["previous_value"] == "9999.00"
            assert conv.context.field_provenance["merchant"]["status"] == "CORRECTED"
            assert conv.context.field_provenance["merchant"]["previous_value"] == "WrongStoreXYZ"


def test_conflicting_merchant_and_date_without_correction_trigger_clarification(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient(
        [
            # Turn 1: Missing enough to search? Give merchant + date -> wait, let's give merchant=UrbanBite
            # wait: merchant alone searches! Let's give merchant + date conflict after a no-match or during turns:
            _interp_json(
                issue_category="DUPLICATE_CHARGE",
                merchant="NoMatchMerchantOne",
                transaction_date="2026-12-06",
                issue_summary="Customer mentioned NoMatchMerchantOne on 2026-12-06.",
            ),
            # Turn 2: Mentions a DIFFERENT merchant AND DIFFERENT date WITHOUT correction cue -> CONFLICT!
            _interp_json(
                issue_category="DUPLICATE_CHARGE",
                merchant="QuickRide Cabs",
                transaction_date="2026-12-10",
                issue_summary="Customer mentioned QuickRide Cabs on 2026-12-10.",
            ),
            # Turn 3: Clarifies merchant -> resolves merchant conflict; date still conflicted!
            _interp_json(
                issue_category="DUPLICATE_CHARGE",
                merchant="QuickRide Cabs",
                transaction_date="2026-12-10",
                issue_summary="Customer confirmed QuickRide Cabs on 2026-12-10.",
            ),
        ]
    )
    with _orch_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]

        r1 = _send_and_process(client, session_ref, "NoMatchMerchantOne on 2026-12-06")
        assert r1["response_type"] == "NO_TRANSACTIONS_FOUND"

        # Turn 2 introduces conflicting merchant and conflicting date without correction words
        r2 = _send_and_process(client, session_ref, "QuickRide Cabs on 2026-12-10")
        assert r2["current_state"] == "ISSUE_COLLECTION"
        assert r2["response_type"] == "CLARIFICATION_REQUIRED"
        assert set(r2["missing_fields"]) >= {"merchant", "transaction_date"}
        assert "NoMatchMerchantOne" in r2["assistant_message"]["content"]
        assert "QuickRide Cabs" in r2["assistant_message"]["content"]

        # Turn 3 clarifies both -> conflicts resolved -> search succeeds!
        r3 = _send_and_process(client, session_ref, "QuickRide Cabs on 2026-12-10 please.")
        assert r3["current_state"] == "TRANSACTION_SELECTION"
        assert r3["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
        assert r3["transaction_candidates"][0]["transaction_reference"] == "SYN-TXN-1018"


def test_unchanged_no_match_search_not_repeated_endlessly(temp_db_engine: Engine) -> None:
    stub = QueuedStubGeminiClient(
        [
            _interp_json(
                issue_category="UNKNOWN",
                merchant="ZetaSpace Airlines",
                amount="99999.00",
                issue_summary="ZetaSpace Airlines charge 99999.",
            ),
            # Second message gives no new search fields (all nulls)
            _interp_json(
                issue_category="UNKNOWN",
                issue_summary="Customer says please check again.",
            ),
        ]
    )
    with _orch_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]
        r1 = _send_and_process(client, session_ref, "ZetaSpace Airlines 99999")
        assert r1["response_type"] == "NO_TRANSACTIONS_FOUND"

        r2 = _send_and_process(client, session_ref, "Please check again.")
        assert r2["response_type"] == "CLARIFICATION_REQUIRED"
        assert r2["current_state"] == "ISSUE_COLLECTION"

        session_factory = create_session_factory(temp_db_engine)
        with session_factory() as verify:
            conv = ConversationService.get_owned_conversation(verify, session_ref)
            search_triggers = [
                ev for ev in conv.agent_events if ev.event_type == "TRANSACTION_SEARCH_TRIGGERED"
            ]
            assert len(search_triggers) == 1


def test_context_survives_session_change_and_app_restart_simulation(tmp_path: Path) -> None:
    db_file = tmp_path / "restart_persist.db"
    engine_1 = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine_1)

    stub_1 = QueuedStubGeminiClient(
        [
            _interp_json(
                issue_category="FAILED_DEBIT",
                payment_method="UPI",
                issue_summary="Failed UPI debit.",
                missing_fields=["merchant", "amount"],
                suggested_question="Which merchant and how much?",
                requires_clarification=True,
            )
        ]
    )
    with _orch_client(engine_1, stub_1, seed=True) as client_1:
        session_ref = client_1.post("/api/v1/conversations").json()["session_reference"]
        r1 = _send_and_process(client_1, session_ref, "My UPI payment failed and money was cut.")
        assert r1["response_type"] == "CLARIFICATION_REQUIRED"
    engine_1.dispose()

    # Simulate backend restart with a brand-new SQLAlchemy engine and FastAPI app instance.
    engine_2 = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    stub_2 = QueuedStubGeminiClient(
        [
            _interp_json(
                issue_category="UNKNOWN",
                merchant="MetroLink Transit",
                amount="250.00",
                issue_summary="Customer provided MetroLink Transit and 250.",
            )
        ]
    )
    try:
        with _orch_client(engine_2, stub_2, seed=False) as client_2:
            r2 = _send_and_process(client_2, session_ref, "MetroLink Transit for 250.")
            assert r2["current_state"] == "TRANSACTION_SELECTION"
            assert r2["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
            assert r2["interpretation_summary"]["issue_category"] == "FAILED_DEBIT"
            assert r2["interpretation_summary"]["extracted_payment_method"] == "UPI"
            assert r2["interpretation_summary"]["context_version"] == 2
            assert r2["transaction_candidates"][0]["transaction_reference"] == "SYN-TXN-1007"
    finally:
        engine_2.dispose()


def test_idempotent_reprocessing_and_concurrent_processing_protection(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "concurrent_orch.db"
    file_engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(file_engine)

    entered_gemini = threading.Event()
    release_gemini = threading.Event()

    class BlockingStubGeminiClient:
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
                issue_category="DUPLICATE_CHARGE",
                merchant="UrbanBite Kitchen",
                amount="640.00",
                payment_method="UPI",
                issue_summary="Duplicate UrbanBite Kitchen charge.",
            )

    stub = BlockingStubGeminiClient()
    try:
        with _orch_client(file_engine, stub, seed=True) as client:
            session_ref = client.post("/api/v1/conversations").json()["session_reference"]
            msg_id = client.post(
                f"/api/v1/conversations/{session_ref}/messages",
                json={"role": "customer", "content": "UrbanBite duplicate 640 UPI"},
            ).json()["id"]

            def call_process() -> tuple[int, dict[str, Any]]:
                r = client.post(
                    f"/api/v1/conversations/{session_ref}/process",
                    json={"message_id": msg_id},
                )
                return r.status_code, r.json()

            with ThreadPoolExecutor(max_workers=2) as pool:
                fut_1 = pool.submit(call_process)
                assert entered_gemini.wait(timeout=3.0)
                # Second concurrent request while Gemini call is in-flight must NOT call Gemini again.
                fut_2 = pool.submit(call_process)
                # Give fut_2 a brief moment to hit the PROCESSING lock before releasing Gemini.
                release_gemini.wait(timeout=0.3)
                release_gemini.set()

                res_1 = fut_1.result(timeout=5.0)
                res_2 = fut_2.result(timeout=5.0)

            statuses = sorted([res_1[0], res_2[0]])
            assert statuses in ([200, 409], [200, 200])
            assert stub.call_count == 1

            # Sequential idempotent replay returns identical 200 response without another Gemini call.
            replay = client.post(
                f"/api/v1/conversations/{session_ref}/process",
                json={"message_id": msg_id},
            )
            assert replay.status_code == 200
            assert stub.call_count == 1
            assert replay.json()["response_type"] == "TRANSACTION_CANDIDATES_FOUND"

            session_factory = create_session_factory(file_engine)
            with session_factory() as verify:
                conv = ConversationService.get_owned_conversation(verify, session_ref)
                assert [m.role for m in conv.messages] == ["customer", "assistant"]
                assert len(conv.transaction_candidates) == 2
                assert conv.context is not None
                assert conv.context.context_version == 1
    finally:
        file_engine.dispose()


def test_orchestration_security_isolation_and_error_guards(
    temp_db_engine: Engine,
) -> None:
    stub = QueuedStubGeminiClient(
        [
            "invalid json",
            GeminiConfigurationError("Missing key"),
            GeminiTimeoutError(),
            GeminiServiceError(),
        ]
    )
    with _orch_client(temp_db_engine, stub) as client:
        sess_a = client.post("/api/v1/conversations").json()["session_reference"]
        sess_b = client.post("/api/v1/conversations").json()["session_reference"]

        msg_a = client.post(
            f"/api/v1/conversations/{sess_a}/messages",
            json={"role": "customer", "content": "UrbanBite 640 UPI"},
        ).json()["id"]
        client.post(
            f"/api/v1/conversations/{sess_b}/messages",
            json={"role": "customer", "content": "Separate session message"},
        )

        # Cross-session message_id
        assert (
            client.post(
                f"/api/v1/conversations/{sess_b}/process",
                json={"message_id": msg_a},
            ).status_code
            == 404
        )

        # Unknown message_id
        assert (
            client.post(
                f"/api/v1/conversations/{sess_a}/process",
                json={"message_id": 999999},
            ).status_code
            == 404
        )

        # Invalid Gemini output -> 502, failed record allows subsequent retry
        r_bad = client.post(
            f"/api/v1/conversations/{sess_a}/process",
            json={"message_id": msg_a},
        )
        assert r_bad.status_code == 502

        # Missing Gemini config -> 503
        r_cfg = client.post(
            f"/api/v1/conversations/{sess_a}/process",
            json={"message_id": msg_a},
        )
        assert r_cfg.status_code == 503

        # Timeout -> 504
        r_to = client.post(
            f"/api/v1/conversations/{sess_a}/process",
            json={"message_id": msg_a},
        )
        assert r_to.status_code == 504

        # Service error -> 503
        r_svc = client.post(
            f"/api/v1/conversations/{sess_a}/process",
            json={"message_id": msg_a},
        )
        assert r_svc.status_code == 503

        # Wrong message role and pre-existing sensitive message
        session_factory = create_session_factory(temp_db_engine)
        with session_factory() as session:
            conv_a = ConversationService.get_owned_conversation(session, sess_a)
            asst_msg = MessageService.add_assistant_message(
                session, conv_a, content="Internal reply", commit=False
            )
            secret_msg = Message(
                conversation_id=conv_a.id,
                role="customer",
                content="My OTP is 482910",
            )
            session.add(secret_msg)
            session.commit()
            asst_id = asst_msg.id
            secret_id = secret_msg.id

        assert (
            client.post(
                f"/api/v1/conversations/{sess_a}/process",
                json={"message_id": asst_id},
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"/api/v1/conversations/{sess_a}/process",
                json={"message_id": secret_id},
            ).status_code
            == 422
        )

        # Terminal conversation rejected
        with session_factory() as session:
            conv_a = ConversationService.get_owned_conversation(session, sess_a)
            conv_a.current_state = ConversationState.CANCELLED.value
            conv_a.status = ConversationState.CANCELLED.value
            session.commit()

        assert (
            client.post(
                f"/api/v1/conversations/{sess_a}/process",
                json={"message_id": msg_a},
            ).status_code
            == 409
        )


def test_atomicity_rollback_on_context_search_and_assistant_failures_then_retry_succeeds(
    temp_db_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    valid_interp = _interp_json(
        issue_category="DUPLICATE_CHARGE",
        merchant="UrbanBite Kitchen",
        amount="640.00",
        payment_method="UPI",
        issue_summary="Duplicate UrbanBite Kitchen charge.",
    )
    stub = QueuedStubGeminiClient([valid_interp, valid_interp, valid_interp, valid_interp])

    with _orch_client(temp_db_engine, stub) as client:
        session_ref = client.post("/api/v1/conversations").json()["session_reference"]
        msg_id = client.post(
            f"/api/v1/conversations/{session_ref}/messages",
            json={"role": "customer", "content": "UrbanBite 640 UPI"},
        ).json()["id"]

        # 1. Failure during context persistence
        monkeypatch.setattr(
            "app.services.conversation_orchestration_service.ConversationOrchestrationService._merge_context",
            staticmethod(
                lambda *_a, **_kw: (_ for _ in ()).throw(
                    OperationalError("INSERT", {}, Exception("context db error"))
                )
            ),
        )
        r1 = client.post(
            f"/api/v1/conversations/{session_ref}/process",
            json={"message_id": msg_id},
        )
        assert r1.status_code == 500
        monkeypatch.undo()

        # 2. Failure during transaction search
        monkeypatch.setattr(
            TransactionSearchService,
            "search_transactions",
            classmethod(
                lambda *_a, **_kw: (_ for _ in ()).throw(
                    OperationalError("SELECT", {}, Exception("search db error"))
                )
            ),
        )
        r2 = client.post(
            f"/api/v1/conversations/{session_ref}/process",
            json={"message_id": msg_id},
        )
        assert r2.status_code == 500
        monkeypatch.undo()

        # 3. Failure while persisting assistant response (after search staged candidates!)
        monkeypatch.setattr(
            MessageService,
            "add_assistant_message",
            staticmethod(
                lambda *_a, **_kw: (_ for _ in ()).throw(
                    OperationalError("INSERT", {}, Exception("assistant db error"))
                )
            ),
        )
        r3 = client.post(
            f"/api/v1/conversations/{session_ref}/process",
            json={"message_id": msg_id},
        )
        assert r3.status_code == 500
        monkeypatch.undo()

        # Verify ZERO partial candidates, ZERO assistant messages, state still ISSUE_COLLECTION.
        session_factory = create_session_factory(temp_db_engine)
        with session_factory() as mid_check:
            conv = ConversationService.get_owned_conversation(mid_check, session_ref)
            assert conv.current_state == "ISSUE_COLLECTION"
            assert mid_check.scalars(select(TransactionCandidate)).all() == []
            assert [m.role for m in conv.messages] == ["customer"]
            assert mid_check.scalar(
                select(MessageProcessRecord).where(MessageProcessRecord.message_id == msg_id)
            ).status == "FAILED"

        # 4. Retry succeeds cleanly once storage recovers!
        r4 = client.post(
            f"/api/v1/conversations/{session_ref}/process",
            json={"message_id": msg_id},
        )
        assert r4.status_code == 200
        assert r4.json()["response_type"] == "TRANSACTION_CANDIDATES_FOUND"
        assert r4.json()["current_state"] == "TRANSACTION_SELECTION"
        assert len(r4.json()["transaction_candidates"]) == 2
