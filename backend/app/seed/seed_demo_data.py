from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, init_db
from app.models.demo_account import DemoAccount
from app.models.transaction import Transaction


@dataclass(frozen=True)
class SeedResult:
    """Summary counts produced by deterministic synthetic data seeding."""

    accounts_inserted: int
    accounts_skipped: int
    transactions_inserted: int
    transactions_skipped: int


DEMO_ACCOUNT_DATA = {
    "account_reference": "DEMO-ACCT-001",
    "display_name": "Aarav Mehta (Synthetic Demo)",
    "currency": "INR",
}


def _utc(year: int, month: int, day: int, hour: int, minute: int) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


# 24 deterministic synthetic transactions covering:
# - UPI and CARD payments
# - COMPLETED, FAILED, FAILED_DEBITED, and PENDING statuses
# - Exact and approximate amount targets
# - Multiple transactions on the same day (2026-12-10 and 2026-12-12)
# - Similar merchant names (FreshBasket*, QuickRide*, CloudStream*)
# - Failed-but-debited and duplicate payment scenarios
SYNTHETIC_TRANSACTIONS: list[dict[str, object]] = [
    {
        "transaction_reference": "SYN-TXN-1001",
        "merchant": "FreshBasket Mart",
        "amount": Decimal("499.00"),
        "currency": "INR",
        "payment_method": "UPI",
        "transaction_date": _utc(2026, 12, 1, 9, 15),
        "description": "Synthetic UPI grocery checkout",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1002",
        "merchant": "FreshBasket Express",
        "amount": Decimal("512.50"),
        "currency": "INR",
        "payment_method": "UPI",
        "transaction_date": _utc(2026, 12, 2, 18, 40),
        "description": "Synthetic quick grocery delivery",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1003",
        "merchant": "QuickRide Cabs",
        "amount": Decimal("340.00"),
        "currency": "INR",
        "payment_method": "UPI",
        "transaction_date": _utc(2026, 12, 3, 8, 20),
        "description": "Synthetic morning commute fare",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1004",
        "merchant": "QuickRide Rentals",
        "amount": Decimal("1249.50"),
        "currency": "INR",
        "payment_method": "CARD",
        "transaction_date": _utc(2026, 12, 4, 14, 10),
        "description": "Synthetic weekend scooter rental",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1005",
        "merchant": "CloudStream Plus",
        "amount": Decimal("649.00"),
        "currency": "INR",
        "payment_method": "CARD",
        "transaction_date": _utc(2026, 12, 5, 11, 0),
        "description": "Synthetic monthly video subscription",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1006",
        "merchant": "CloudStream Music",
        "amount": Decimal("199.00"),
        "currency": "INR",
        "payment_method": "UPI",
        "transaction_date": _utc(2026, 12, 5, 11, 45),
        "description": "Synthetic music streaming renewal",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1007",
        "merchant": "MetroLink Transit",
        "amount": Decimal("250.00"),
        "currency": "INR",
        "payment_method": "UPI",
        "transaction_date": _utc(2026, 12, 6, 17, 30),
        "description": "Synthetic metro smartcard recharge debited on failed attempt",
        "status": "FAILED_DEBITED",
    },
    {
        "transaction_reference": "SYN-TXN-1008",
        "merchant": "BrightPay Utilities",
        "amount": Decimal("1987.45"),
        "currency": "INR",
        "payment_method": "UPI",
        "transaction_date": _utc(2026, 12, 7, 10, 5),
        "description": "Synthetic electricity bill failed at biller after debit",
        "status": "FAILED_DEBITED",
    },
    {
        "transaction_reference": "SYN-TXN-1009",
        "merchant": "NorthStar Pharmacy",
        "amount": Decimal("842.75"),
        "currency": "INR",
        "payment_method": "CARD",
        "transaction_date": _utc(2026, 12, 8, 19, 12),
        "description": "Synthetic pharmacy card purchase",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1010",
        "merchant": "BlueWave Telecom",
        "amount": Decimal("999.00"),
        "currency": "INR",
        "payment_method": "CARD",
        "transaction_date": _utc(2026, 12, 9, 13, 20),
        "description": "Synthetic broadband plan payment (first charge)",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1011",
        "merchant": "BlueWave Telecom",
        "amount": Decimal("999.00"),
        "currency": "INR",
        "payment_method": "CARD",
        "transaction_date": _utc(2026, 12, 9, 13, 22),
        "description": "Synthetic broadband plan payment (possible duplicate charge)",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1012",
        "merchant": "Roast & Crumb Bakery",
        "amount": Decimal("285.00"),
        "currency": "INR",
        "payment_method": "UPI",
        "transaction_date": _utc(2026, 12, 10, 8, 50),
        "description": "Synthetic breakfast coffee and pastries",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1013",
        "merchant": "CityFuel Station",
        "amount": Decimal("2450.00"),
        "currency": "INR",
        "payment_method": "CARD",
        "transaction_date": _utc(2026, 12, 10, 12, 15),
        "description": "Synthetic fuel station card swipe",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1014",
        "merchant": "PixelArcade Store",
        "amount": Decimal("1499.00"),
        "currency": "INR",
        "payment_method": "CARD",
        "transaction_date": _utc(2026, 12, 10, 21, 5),
        "description": "Synthetic digital game store attempt declined at gateway",
        "status": "FAILED",
    },
    {
        "transaction_reference": "SYN-TXN-1015",
        "merchant": "Apex Electronics Hub",
        "amount": Decimal("3199.20"),
        "currency": "INR",
        "payment_method": "CARD",
        "transaction_date": _utc(2026, 12, 11, 16, 42),
        "description": "Synthetic wireless accessories purchase",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1016",
        "merchant": "UrbanBite Kitchen",
        "amount": Decimal("640.00"),
        "currency": "INR",
        "payment_method": "UPI",
        "transaction_date": _utc(2026, 12, 12, 13, 10),
        "description": "Synthetic lunch order UPI payment (first debit)",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1017",
        "merchant": "UrbanBite Kitchen",
        "amount": Decimal("640.00"),
        "currency": "INR",
        "payment_method": "UPI",
        "transaction_date": _utc(2026, 12, 12, 13, 13),
        "description": "Synthetic lunch order UPI payment (duplicate debit)",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1018",
        "merchant": "QuickRide Cabs",
        "amount": Decimal("415.00"),
        "currency": "INR",
        "payment_method": "UPI",
        "transaction_date": _utc(2026, 12, 12, 18, 25),
        "description": "Synthetic evening return cab ride",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1019",
        "merchant": "FreshBasket Mart",
        "amount": Decimal("1120.30"),
        "currency": "INR",
        "payment_method": "CARD",
        "transaction_date": _utc(2026, 12, 12, 20, 5),
        "description": "Synthetic household restock purchase",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1020",
        "merchant": "SkyWay Domestic Air",
        "amount": Decimal("5480.00"),
        "currency": "INR",
        "payment_method": "CARD",
        "transaction_date": _utc(2026, 12, 13, 7, 55),
        "description": "Synthetic flight booking pending settlement",
        "status": "PENDING",
    },
    {
        "transaction_reference": "SYN-TXN-1021",
        "merchant": "GreenLeaf Organics",
        "amount": Decimal("760.00"),
        "currency": "INR",
        "payment_method": "UPI",
        "transaction_date": _utc(2026, 12, 13, 15, 30),
        "description": "Synthetic organic produce order failed before debit",
        "status": "FAILED",
    },
    {
        "transaction_reference": "SYN-TXN-1022",
        "merchant": "Horizon Bookshop",
        "amount": Decimal("895.00"),
        "currency": "INR",
        "payment_method": "CARD",
        "transaction_date": _utc(2026, 12, 14, 11, 20),
        "description": "Synthetic technical books purchase",
        "status": "COMPLETED",
    },
    {
        "transaction_reference": "SYN-TXN-1023",
        "merchant": "SwiftParcel Courier",
        "amount": Decimal("325.00"),
        "currency": "INR",
        "payment_method": "UPI",
        "transaction_date": _utc(2026, 12, 14, 16, 10),
        "description": "Synthetic parcel pickup fee debited despite booking failure",
        "status": "FAILED_DEBITED",
    },
    {
        "transaction_reference": "SYN-TXN-1024",
        "merchant": "Lakeview Fitness Club",
        "amount": Decimal("2200.00"),
        "currency": "INR",
        "payment_method": "CARD",
        "transaction_date": _utc(2026, 12, 15, 9, 0),
        "description": "Synthetic monthly gym membership charge",
        "status": "COMPLETED",
    },
]


def seed_demo_data(session: Session) -> SeedResult:
    """Deterministically seed synthetic demo account and transactions without overwriting existing data."""
    accounts_inserted = 0
    accounts_skipped = 0
    transactions_inserted = 0
    transactions_skipped = 0

    account = session.scalar(
        select(DemoAccount).where(
            DemoAccount.account_reference == DEMO_ACCOUNT_DATA["account_reference"]
        )
    )
    if account is None:
        account = DemoAccount(**DEMO_ACCOUNT_DATA)
        session.add(account)
        session.flush()
        accounts_inserted = 1
    else:
        accounts_skipped = 1

    existing_refs = set(
        session.scalars(
            select(Transaction.transaction_reference).where(
                Transaction.transaction_reference.in_(
                    [str(item["transaction_reference"]) for item in SYNTHETIC_TRANSACTIONS]
                )
            )
        ).all()
    )

    for item in SYNTHETIC_TRANSACTIONS:
        tx_ref = str(item["transaction_reference"])
        if tx_ref in existing_refs:
            transactions_skipped += 1
            continue

        session.add(
            Transaction(
                account_id=account.id,
                transaction_reference=tx_ref,
                merchant=str(item["merchant"]),
                amount=item["amount"],  # type: ignore[arg-type]
                currency=str(item["currency"]),
                payment_method=str(item["payment_method"]),
                transaction_date=item["transaction_date"],  # type: ignore[arg-type]
                description=str(item["description"]),
                status=str(item["status"]),
            )
        )
        transactions_inserted += 1

    session.commit()
    return SeedResult(
        accounts_inserted=accounts_inserted,
        accounts_skipped=accounts_skipped,
        transactions_inserted=transactions_inserted,
        transactions_skipped=transactions_skipped,
    )


def main() -> None:
    """Initialize schema if needed and run the synthetic data seeder."""
    init_db()
    with SessionLocal() as session:
        result = seed_demo_data(session)

    print(
        "Seed complete: "
        f"accounts_inserted={result.accounts_inserted}, "
        f"accounts_skipped={result.accounts_skipped}, "
        f"transactions_inserted={result.transactions_inserted}, "
        f"transactions_skipped={result.transactions_skipped}"
    )


if __name__ == "__main__":
    main()
