from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utc_now

if TYPE_CHECKING:
    from app.models.demo_account import DemoAccount
    from app.models.dispute_case import DisputeCase
    from app.models.dispute_draft import DisputeDraft
    from app.models.transaction_candidate import TransactionCandidate


class Transaction(Base):
    """Synthetic banking transaction belonging to a demo account."""

    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_transactions_amount_positive"),
        Index("ix_transactions_account_date", "account_id", "transaction_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("demo_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transaction_reference: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    merchant: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2, asdecimal=True), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    payment_method: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    transaction_date: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)

    account: Mapped[DemoAccount] = relationship(back_populates="transactions")
    dispute_drafts: Mapped[list[DisputeDraft]] = relationship(back_populates="transaction")
    dispute_cases: Mapped[list[DisputeCase]] = relationship(back_populates="transaction")
    transaction_candidates: Mapped[list[TransactionCandidate]] = relationship(
        back_populates="transaction"
    )
