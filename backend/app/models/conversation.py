from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utc_now

if TYPE_CHECKING:
    from app.models.agent_event import AgentEvent
    from app.models.conversation_context import ConversationContext
    from app.models.demo_account import DemoAccount
    from app.models.dispute_case import DisputeCase
    from app.models.dispute_confirmation import DisputeConfirmation
    from app.models.dispute_draft import DisputeDraft
    from app.models.message import Message
    from app.models.message_process_record import MessageProcessRecord
    from app.models.transaction_candidate import TransactionCandidate


class Conversation(Base):
    """Customer dispute intake session owned and transitioned by the backend."""

    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    session_reference: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("demo_accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    current_state: Mapped[str] = mapped_column(String(64), nullable=False, default="GREETING")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE", index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    account: Mapped[DemoAccount] = relationship(back_populates="conversations")
    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Message.created_at",
    )
    agent_events: Mapped[list[AgentEvent]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="AgentEvent.created_at",
    )
    dispute_drafts: Mapped[list[DisputeDraft]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="DisputeDraft.draft_version",
    )
    dispute_confirmations: Mapped[list[DisputeConfirmation]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="DisputeConfirmation.created_at",
    )
    dispute_cases: Mapped[list[DisputeCase]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    transaction_candidates: Mapped[list[TransactionCandidate]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="TransactionCandidate.created_at",
    )
    context: Mapped[ConversationContext | None] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        uselist=False,
    )
    process_records: Mapped[list[MessageProcessRecord]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
