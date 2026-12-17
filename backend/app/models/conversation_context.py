from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, Date, ForeignKey, Integer, JSON, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utc_now

if TYPE_CHECKING:
    from app.models.conversation import Conversation


class ConversationContext(Base):
    """Persisted multi-turn extracted context and field provenance for a conversation."""

    __tablename__ = "conversation_contexts"
    __table_args__ = (
        CheckConstraint("context_version >= 1", name="ck_conversation_contexts_version_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    issue_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    merchant: Mapped[str | None] = mapped_column(String(120), nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2, asdecimal=True), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    transaction_date: Mapped[date | None] = mapped_column(Date(), nullable=True)
    payment_method: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description: Mapped[str | None] = mapped_column(String(200), nullable=True)
    fields_requiring_clarification: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
    )
    field_provenance: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    explanation_state: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
    )
    last_search_signature: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_clarification_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    latest_customer_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    context_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    conversation: Mapped[Conversation] = relationship(back_populates="context")
