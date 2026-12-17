from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utc_now

if TYPE_CHECKING:
    from app.models.conversation import Conversation
    from app.models.transaction import Transaction


class DisputeDraft(Base):
    """Versioned structured dispute draft awaiting explicit customer confirmation."""

    __tablename__ = "dispute_drafts"
    __table_args__ = (
        UniqueConstraint(
            "conversation_id",
            "draft_version",
            name="uq_dispute_drafts_conversation_version",
        ),
        CheckConstraint("draft_version >= 1", name="ck_dispute_drafts_version_positive"),
        Index(
            "uq_dispute_drafts_one_active_per_conv",
            "conversation_id",
            unique=True,
            sqlite_where=text("status IN ('DRAFT', 'READY_FOR_REVIEW', 'INCOMPLETE')"),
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
    draft_reference: Mapped[str | None] = mapped_column(
        String(64),
        unique=True,
        nullable=True,
        index=True,
    )
    issue_category: Mapped[str] = mapped_column(String(64), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    structured_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    transaction_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    expected_outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    actual_outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    timeline_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    merchant_contacted: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    merchant_contact_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    refund_reversal_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    missing_or_unknown_fields: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    field_provenance: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    draft_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="DRAFT", index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    conversation: Mapped[Conversation] = relationship(back_populates="dispute_drafts")
    transaction: Mapped[Transaction] = relationship(back_populates="dispute_drafts")
