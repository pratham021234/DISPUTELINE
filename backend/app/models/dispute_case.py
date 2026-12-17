from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, ForeignKey, Integer, JSON, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utc_now

if TYPE_CHECKING:
    from app.models.conversation import Conversation
    from app.models.demo_account import DemoAccount
    from app.models.dispute_confirmation import DisputeConfirmation
    from app.models.dispute_draft import DisputeDraft
    from app.models.transaction import Transaction


class DisputeCase(Base):
    """Simulated dispute case created only after valid customer confirmation."""

    __tablename__ = "dispute_cases"
    __table_args__ = (
        UniqueConstraint("conversation_id", name="uq_dispute_cases_one_per_conversation"),
        UniqueConstraint("confirmation_id", name="uq_dispute_cases_confirmation_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("demo_accounts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    draft_id: Mapped[int | None] = mapped_column(
        ForeignKey("dispute_drafts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    draft_reference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirmed_draft_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confirmed_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirmation_id: Mapped[int | None] = mapped_column(
        ForeignKey("dispute_confirmations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    case_reference: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    issue_category: Mapped[str] = mapped_column(String(64), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    structured_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    transaction_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    disputed_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2, asdecimal=True),
        nullable=True,
    )
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    requested_resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN", index=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    conversation: Mapped[Conversation] = relationship(back_populates="dispute_cases")
    account: Mapped[DemoAccount | None] = relationship()
    transaction: Mapped[Transaction] = relationship(back_populates="dispute_cases")
    draft: Mapped[DisputeDraft | None] = relationship()
    confirmation: Mapped[DisputeConfirmation | None] = relationship(
        foreign_keys=[confirmation_id],
        post_update=True,
    )
