from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Text, UniqueConstraint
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
    issue_category: Mapped[str] = mapped_column(String(64), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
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
