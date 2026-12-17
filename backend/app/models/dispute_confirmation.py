from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utc_now

if TYPE_CHECKING:
    from app.models.conversation import Conversation
    from app.models.dispute_case import DisputeCase
    from app.models.dispute_draft import DisputeDraft
    from app.models.transaction import Transaction


class DisputeConfirmation(Base):
    """Persisted explicit confirmation intent bound to an exact DisputeDraft version and hash."""

    __tablename__ = "dispute_confirmations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'CONFIRMED', 'CANCELLED', 'INVALIDATED', 'EXPIRED')",
            name="ck_dispute_confirmations_status_valid",
        ),
        CheckConstraint("draft_version >= 1", name="ck_dispute_confirmations_draft_version_pos"),
        Index(
            "uq_dispute_confirmations_one_pending_per_conv",
            "conversation_id",
            unique=True,
            sqlite_where=text("status = 'PENDING'"),
        ),
        Index(
            "uq_dispute_confirmations_one_confirmed_per_conv",
            "conversation_id",
            unique=True,
            sqlite_where=text("status = 'CONFIRMED'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    reference_hash: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        nullable=False,
        index=True,
    )
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    draft_id: Mapped[int] = mapped_column(
        ForeignKey("dispute_drafts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    draft_version: Mapped[int] = mapped_column(Integer, nullable=False)
    draft_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dispute_case_id: Mapped[int | None] = mapped_column(
        ForeignKey("dispute_cases.id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="PENDING",
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    conversation: Mapped[Conversation] = relationship(back_populates="dispute_confirmations")
    draft: Mapped[DisputeDraft] = relationship()
    transaction: Mapped[Transaction] = relationship()
    dispute_case: Mapped[DisputeCase | None] = relationship(
        foreign_keys=[dispute_case_id],
        post_update=True,
    )
