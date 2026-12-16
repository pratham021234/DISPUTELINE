from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utc_now

if TYPE_CHECKING:
    from app.models.conversation import Conversation
    from app.models.transaction import Transaction


class TransactionCandidate(Base):
    """Persisted transaction match candidate offered to a customer for a specific search batch."""

    __tablename__ = "transaction_candidates"
    __table_args__ = (
        UniqueConstraint(
            "conversation_id",
            "search_reference",
            "transaction_id",
            name="uq_tx_candidates_conv_search_tx",
        ),
        CheckConstraint(
            "match_score >= 0 AND match_score <= 100",
            name="ck_transaction_candidates_score_bounds",
        ),
        CheckConstraint(
            "status IN ('CANDIDATE', 'SELECTED', 'NOT_SELECTED')",
            name="ck_transaction_candidates_status_valid",
        ),
        Index(
            "ix_tx_candidates_conv_search_status",
            "conversation_id",
            "search_reference",
            "status",
        ),
        Index(
            "uq_tx_candidates_one_selected_per_conv",
            "conversation_id",
            unique=True,
            sqlite_where=text("status = 'SELECTED'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    search_reference: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    match_score: Mapped[Decimal] = mapped_column(Numeric(5, 2, asdecimal=True), nullable=False)
    match_reasons: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="CANDIDATE",
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    selected_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True, default=None)

    conversation: Mapped[Conversation] = relationship(back_populates="transaction_candidates")
    transaction: Mapped[Transaction] = relationship(back_populates="transaction_candidates")
