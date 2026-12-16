from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import DemoAccount, Transaction
from app.seed.seed_demo_data import SYNTHETIC_TRANSACTIONS, seed_demo_data


def test_seed_demo_data_inserts_expected_synthetic_records(db_session: Session) -> None:
    result = seed_demo_data(db_session)

    assert result.accounts_inserted == 1
    assert result.accounts_skipped == 0
    assert result.transactions_inserted == len(SYNTHETIC_TRANSACTIONS)
    assert result.transactions_inserted >= 20
    assert result.transactions_skipped == 0

    accounts = db_session.scalars(select(DemoAccount)).all()
    assert len(accounts) == 1
    assert accounts[0].account_reference == "DEMO-ACCT-001"

    transactions = db_session.scalars(select(Transaction)).all()
    assert len(transactions) == len(SYNTHETIC_TRANSACTIONS)
    assert all(isinstance(tx.amount, Decimal) for tx in transactions)

    payment_methods = {tx.payment_method for tx in transactions}
    assert {"UPI", "CARD"}.issubset(payment_methods)

    statuses = {tx.status for tx in transactions}
    assert {"COMPLETED", "FAILED", "FAILED_DEBITED"}.issubset(statuses)


def test_seed_demo_data_is_idempotent_and_preserves_existing_records(db_session: Session) -> None:
    first = seed_demo_data(db_session)
    assert first.accounts_inserted == 1
    assert first.transactions_inserted == len(SYNTHETIC_TRANSACTIONS)

    # Add a custom non-seed transaction to verify seeder never erases existing data.
    account = db_session.scalar(select(DemoAccount))
    assert account is not None
    custom_tx = Transaction(
        account_id=account.id,
        transaction_reference="CUSTOM-KEEP-999",
        merchant="Custom Preserved Merchant",
        amount=Decimal("77.77"),
        currency="INR",
        payment_method="UPI",
        transaction_date=account.created_at,
        description="Must survive re-seeding",
        status="COMPLETED",
    )
    db_session.add(custom_tx)
    db_session.commit()

    second = seed_demo_data(db_session)
    assert second.accounts_inserted == 0
    assert second.accounts_skipped == 1
    assert second.transactions_inserted == 0
    assert second.transactions_skipped == len(SYNTHETIC_TRANSACTIONS)

    account_count = db_session.scalar(select(func.count(DemoAccount.id)))
    tx_count = db_session.scalar(select(func.count(Transaction.id)))
    assert account_count == 1
    assert tx_count == len(SYNTHETIC_TRANSACTIONS) + 1

    preserved = db_session.scalar(
        select(Transaction).where(Transaction.transaction_reference == "CUSTOM-KEEP-999")
    )
    assert preserved is not None
    assert preserved.amount == Decimal("77.77")
