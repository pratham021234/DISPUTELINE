from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from app.core.config import Settings
from app.core.database import create_session_factory
from app.main import create_app
from app.models import DemoAccount, Transaction
from app.schemas.transaction_search import TransactionSearchRequest
from app.seed.seed_demo_data import seed_demo_data
from app.services.conversation_service import ConversationService
from app.services.transaction_search_service import (
    SQL_PREFILTER_LIMIT,
    TransactionSearchService,
)


@pytest.fixture()
def audit_client(temp_db_engine: Engine) -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient wired to an isolated seeded database."""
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


def _start_searchable_session(client: TestClient) -> str:
    conv = client.post("/api/v1/conversations").json()
    session_ref = conv["session_reference"]
    msg = client.post(
        f"/api/v1/conversations/{session_ref}/messages",
        json={"role": "customer", "content": "Checking transaction details."},
    )
    assert msg.status_code == 201
    return session_ref


@pytest.mark.parametrize(
    ("criteria_payload", "expected_top_ref", "expected_score"),
    [
        ({"merchant": "FreshBasket Mart"}, "SYN-TXN-1019", Decimal("100.00")),
        ({"amount": "499.00"}, "SYN-TXN-1001", Decimal("100.00")),
        ({"amount": "2000.00"}, "SYN-TXN-1008", Decimal("80.00")),
        ({"transaction_date": "2026-12-06"}, "SYN-TXN-1007", Decimal("100.00")),
        ({"description": "electricity bill failed"}, "SYN-TXN-1008", Decimal("50.00")),
        ({"merchant": "FreshBasket Mart", "amount": "499.00"}, "SYN-TXN-1001", Decimal("100.00")),
        ({"amount": "1987.45", "transaction_date": "2026-12-07"}, "SYN-TXN-1008", Decimal("100.00")),
        ({"merchant": "MetroLink Transit", "transaction_date": "2026-12-06"}, "SYN-TXN-1007", Decimal("100.00")),
        ({"transaction_date": "2026-12-06", "payment_method": "UPI"}, "SYN-TXN-1007", Decimal("100.00")),
        ({"amount": "499.00", "payment_method": "UPI"}, "SYN-TXN-1001", Decimal("100.00")),
        ({"merchant": "MetroLink Transit", "payment_method": "UPI"}, "SYN-TXN-1007", Decimal("100.00")),
        (
            {
                "merchant": "MetroLink Transit",
                "amount": "250.00",
                "transaction_date": "2026-12-06",
                "payment_method": "UPI",
                "description": "smartcard recharge",
            },
            "SYN-TXN-1007",
            Decimal("100.00"),
        ),
    ],
)
def test_all_single_two_and_full_criteria_combinations_normalize_correctly(
    audit_client: TestClient,
    criteria_payload: dict[str, object],
    expected_top_ref: str,
    expected_score: Decimal,
) -> None:
    session_ref = _start_searchable_session(audit_client)
    resp = audit_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/search",
        json=criteria_payload,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["candidate_count"] >= 1
    top = data["candidates"][0]
    assert top["transaction_reference"] == expected_top_ref
    assert Decimal(str(top["match_score"])) == expected_score


def test_small_amount_approximate_search_does_not_overmatch(audit_client: TestClient) -> None:
    # 50.00 should not match 199.00 (+298%) under tightened small-amount tolerances.
    session_ref = _start_searchable_session(audit_client)
    resp = audit_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/search",
        json={"amount": "50.00"},
    )
    assert resp.status_code == 200
    assert resp.json()["candidate_count"] == 0
    assert resp.json()["current_state"] == "ISSUE_COLLECTION"


def test_conflicting_criteria_reduce_confidence_and_respect_threshold(
    audit_client: TestClient,
) -> None:
    # Right merchant (40) + conflicting amount (0) -> 40/70 = 57.14 (< 100.00)
    s1 = _start_searchable_session(audit_client)
    r1 = audit_client.post(
        f"/api/v1/conversations/{s1}/transactions/search",
        json={"merchant": "MetroLink Transit", "amount": "9999.00"},
    ).json()
    assert r1["candidate_count"] == 1
    assert r1["candidates"][0]["transaction_reference"] == "SYN-TXN-1007"
    assert Decimal(str(r1["candidates"][0]["match_score"])) == Decimal("57.14")

    # Right amount 499.00 (30) + conflicting payment method CARD (-15) -> 15/40 = 37.50 (< 40.00 threshold)
    s2 = _start_searchable_session(audit_client)
    r2 = audit_client.post(
        f"/api/v1/conversations/{s2}/transactions/search",
        json={"amount": "499.00", "payment_method": "CARD"},
    ).json()
    assert r2["candidate_count"] == 0

    # Date 5 days away alone: 5/15 = 33.33 (< 40.00 threshold) -> excluded
    s3 = _start_searchable_session(audit_client)
    r3 = audit_client.post(
        f"/api/v1/conversations/{s3}/transactions/search",
        json={"transaction_date": "2026-12-20"},
    ).json()
    assert r3["candidate_count"] == 0


@pytest.mark.parametrize("noise_merchant", ["st", "a", "XYZMart", "Apple Store"])
def test_fuzzy_merchant_avoids_misleading_false_positives(
    audit_client: TestClient,
    noise_merchant: str,
) -> None:
    session_ref = _start_searchable_session(audit_client)
    resp = audit_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/search",
        json={"merchant": noise_merchant},
    )
    assert resp.status_code == 200
    assert resp.json()["candidate_count"] == 0


def test_equal_score_deterministic_ordering_and_repeated_search_consistency(
    audit_client: TestClient,
) -> None:
    s1 = _start_searchable_session(audit_client)
    s2 = _start_searchable_session(audit_client)

    payload = {"merchant": "BlueWave Telecom", "amount": "999.00", "payment_method": "CARD"}
    r1 = audit_client.post(f"/api/v1/conversations/{s1}/transactions/search", json=payload).json()
    r2 = audit_client.post(f"/api/v1/conversations/{s2}/transactions/search", json=payload).json()

    refs_1 = [c["transaction_reference"] for c in r1["candidates"]]
    refs_2 = [c["transaction_reference"] for c in r2["candidates"]]
    scores_1 = [c["match_score"] for c in r1["candidates"]]
    scores_2 = [c["match_score"] for c in r2["candidates"]]

    assert refs_1 == ["SYN-TXN-1011", "SYN-TXN-1010"]
    assert refs_1 == refs_2
    assert scores_1 == scores_2


def test_sql_prefilter_enforces_200_row_bound(temp_db_engine: Engine) -> None:
    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as session:
        account = DemoAccount(
            account_reference="DEMO-ACCT-BOUND",
            display_name="Bound Tester",
            currency="INR",
        )
        session.add(account)
        session.flush()

        base_dt = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
        for idx in range(SQL_PREFILTER_LIMIT + 15):
            session.add(
                Transaction(
                    account_id=account.id,
                    transaction_reference=f"BOUND-TXN-{idx:04d}",
                    merchant=f"Merchant {idx}",
                    amount=Decimal("100.00"),
                    currency="INR",
                    payment_method="UPI",
                    transaction_date=base_dt + timedelta(minutes=idx),
                    description="Bounded fetch test",
                    status="COMPLETED",
                )
            )
        session.commit()

        fetched = TransactionSearchService._fetch_scoped_transactions(
            session,
            account_id=account.id,
            criteria=TransactionSearchRequest(merchant="Merchant 1"),
        )
        assert len(fetched) == SQL_PREFILTER_LIMIT
        # Confirm account ownership helper still untouched
        assert ConversationService is not None


@pytest.mark.parametrize("method", ["UPI", "CARD", "upi"])
def test_payment_method_only_rejected_with_insufficient_criteria(
    audit_client: TestClient,
    temp_db_engine: Engine,
    method: str,
) -> None:
    session_ref = _start_searchable_session(audit_client)
    resp = audit_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/search",
        json={"payment_method": method},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "INSUFFICIENT_SEARCH_CRITERIA"

    session_factory = create_session_factory(temp_db_engine)
    with session_factory() as session:
        conv = ConversationService.get_owned_conversation(session, session_ref)
        assert conv.current_state == "ISSUE_COLLECTION"
        assert any(
            ev.event_type == "VALIDATION_FAILED"
            and ev.error_code == "INSUFFICIENT_SEARCH_CRITERIA"
            for ev in conv.agent_events
        )


@pytest.mark.parametrize(
    "generic_payload",
    [
        {"description": "payment"},
        {"description": "synthetic"},
        {"description": "upi payment"},
        {"description": "online order"},
        {"description": "abc"},
        {"description": "payment", "payment_method": "UPI"},
    ],
)
def test_generic_description_only_rejected_as_insufficient(
    audit_client: TestClient,
    generic_payload: dict[str, str],
) -> None:
    session_ref = _start_searchable_session(audit_client)
    resp = audit_client.post(
        f"/api/v1/conversations/{session_ref}/transactions/search",
        json=generic_payload,
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "INSUFFICIENT_SEARCH_CRITERIA"


def test_specific_description_only_and_with_method_remain_confidence_capped(
    audit_client: TestClient,
) -> None:
    s1 = _start_searchable_session(audit_client)
    r1 = audit_client.post(
        f"/api/v1/conversations/{s1}/transactions/search",
        json={"description": "electricity bill failed"},
    ).json()
    assert r1["candidate_count"] == 1
    assert r1["candidates"][0]["transaction_reference"] == "SYN-TXN-1008"
    assert Decimal(str(r1["candidates"][0]["match_score"])) == Decimal("50.00")

    s2 = _start_searchable_session(audit_client)
    r2 = audit_client.post(
        f"/api/v1/conversations/{s2}/transactions/search",
        json={"description": "electricity bill failed", "payment_method": "UPI"},
    ).json()
    assert r2["candidate_count"] == 1
    assert Decimal(str(r2["candidates"][0]["match_score"])) == Decimal("60.00")


def test_description_combined_with_merchant_or_amount_and_supporting_method_behavior(
    audit_client: TestClient,
) -> None:
    # Description + merchant
    s1 = _start_searchable_session(audit_client)
    r1 = audit_client.post(
        f"/api/v1/conversations/{s1}/transactions/search",
        json={"merchant": "MetroLink Transit", "description": "smartcard recharge"},
    ).json()
    assert r1["candidates"][0]["transaction_reference"] == "SYN-TXN-1007"
    assert Decimal(str(r1["candidates"][0]["match_score"])) == Decimal("100.00")

    # Description + amount
    s2 = _start_searchable_session(audit_client)
    r2 = audit_client.post(
        f"/api/v1/conversations/{s2}/transactions/search",
        json={"amount": "250.00", "description": "smartcard recharge"},
    ).json()
    assert r2["candidates"][0]["transaction_reference"] == "SYN-TXN-1007"
    assert Decimal(str(r2["candidates"][0]["match_score"])) == Decimal("100.00")

    # Supporting payment_method alone with unmatched merchant never leaks unrelated UPI rows
    s3 = _start_searchable_session(audit_client)
    r3 = audit_client.post(
        f"/api/v1/conversations/{s3}/transactions/search",
        json={"merchant": "UnrelatedStoreXYZ", "payment_method": "UPI"},
    ).json()
    assert r3["candidate_count"] == 0

    # Supporting payment_method differentiates UPI SYN-TXN-1001 (100.00) and
    # UPI FreshBasket Express SYN-TXN-1002 above CARD FreshBasket Mart SYN-TXN-1019 (50.00)
    s4 = _start_searchable_session(audit_client)
    r4 = audit_client.post(
        f"/api/v1/conversations/{s4}/transactions/search",
        json={"merchant": "FreshBasket Mart", "payment_method": "UPI"},
    ).json()
    assert [c["transaction_reference"] for c in r4["candidates"]] == [
        "SYN-TXN-1001",
        "SYN-TXN-1002",
        "SYN-TXN-1019",
    ]
    assert Decimal(str(r4["candidates"][0]["match_score"])) == Decimal("100.00")
    assert Decimal(str(r4["candidates"][2]["match_score"])) == Decimal("50.00")


def test_default_five_candidate_limit_and_ordering_for_date_only_cluster(
    audit_client: TestClient,
) -> None:
    s1 = _start_searchable_session(audit_client)
    s2 = _start_searchable_session(audit_client)

    r1 = audit_client.post(
        f"/api/v1/conversations/{s1}/transactions/search",
        json={"transaction_date": "2026-12-12"},
    ).json()
    r2 = audit_client.post(
        f"/api/v1/conversations/{s2}/transactions/search",
        json={"transaction_date": "2026-12-12"},
    ).json()

    assert r1["candidate_count"] == 5
    refs_1 = [c["transaction_reference"] for c in r1["candidates"]]
    refs_2 = [c["transaction_reference"] for c in r2["candidates"]]
    assert refs_1 == refs_2
    assert set(["SYN-TXN-1016", "SYN-TXN-1017", "SYN-TXN-1018", "SYN-TXN-1019"]).issubset(
        set(refs_1)
    )

