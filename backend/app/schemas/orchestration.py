from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.conversation import MessageResponse
from app.schemas.draft import DisputeDraftResponse
from app.schemas.transaction_search import TransactionCandidateResponse


class ProcessResponseType(str, Enum):
    """Controlled backend orchestration response types."""

    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    TRANSACTION_CANDIDATES_FOUND = "TRANSACTION_CANDIDATES_FOUND"
    NO_TRANSACTIONS_FOUND = "NO_TRANSACTIONS_FOUND"
    DRAFT_PREPARED = "DRAFT_PREPARED"
    DRAFT_UPDATED = "DRAFT_UPDATED"
    PROCESSING_COMPLETED = "PROCESSING_COMPLETED"


class ProcessMessageRequest(BaseModel):
    """Request payload referencing an existing persisted customer message to orchestrate."""

    model_config = ConfigDict(extra="forbid")

    message_id: int = Field(..., gt=0)


class InterpretationSummary(BaseModel):
    """Customer-safe summary of persisted multi-turn context and latest issue interpretation."""

    issue_category: str | None = None
    issue_summary: str
    extracted_merchant: str | None = None
    extracted_amount: Decimal | None = None
    extracted_currency: str | None = None
    extracted_transaction_date: date | None = None
    extracted_payment_method: str | None = None
    context_version: int


class ProcessMessageResponse(BaseModel):
    """Structured backend-controlled orchestration result for a customer message."""

    session_reference: str
    message_id: int
    current_state: str
    response_type: ProcessResponseType
    assistant_message: MessageResponse | None = None
    interpretation_summary: InterpretationSummary | None = None
    missing_fields: list[str] = Field(default_factory=list)
    search_reference: str | None = None
    transaction_candidates: list[TransactionCandidateResponse] = Field(default_factory=list)
    dispute_draft: DisputeDraftResponse | None = None
    requires_customer_action: bool
