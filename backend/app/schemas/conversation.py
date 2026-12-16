from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ConversationResponse(BaseModel):
    """Public representation of a dispute intake conversation (never exposes internal account_id)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    session_reference: str
    current_state: str
    status: str
    created_at: datetime
    updated_at: datetime


class MessageCreateRequest(BaseModel):
    """Inbound message payload submitted on the public conversation endpoint."""

    model_config = ConfigDict(extra="forbid")

    role: str = Field(default="customer", description="Public caller role; only 'customer' is allowed.")
    content: str = Field(..., description="Customer message text.")


class MessageResponse(BaseModel):
    """Public representation of a persisted conversation message."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    created_at: datetime


class MessageListResponse(BaseModel):
    """Paginated chronological message history for an owned conversation."""

    session_reference: str
    current_state: str
    status: str
    messages: list[MessageResponse]
    total: int
    limit: int
    offset: int
    has_more: bool
