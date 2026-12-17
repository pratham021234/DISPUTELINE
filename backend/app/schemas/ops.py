from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.confirmation import SIMULATION_NOTICE
from app.schemas.draft import DraftTransactionSnapshot


class OpsDashboardResponse(BaseModel):
    """Read-only operational overview aggregated directly from persisted SQLite records."""

    model_config = ConfigDict(extra="forbid")

    simulation_notice: str = SIMULATION_NOTICE
    total_conversations: int
    nonterminal_conversations: int
    conversations_by_state: dict[str, int]
    total_cases: int
    cases_by_status: dict[str, int]
    total_transaction_searches: int
    confirmations_by_status: dict[str, int]
    pending_confirmations: int
    total_agent_events: int
    total_processing_attempts: int
    failed_processing_attempts: int
    active_processing_records: int
    unresolved_failed_processing_records: int
    failed_understanding_attempts: int
    validation_failures: int
    unique_conversations_with_failures: int
    processing_records_by_status: dict[str, int]
    metric_definitions: dict[str, str]


class OpsEventItem(BaseModel):
    """Sanitized observable workflow, model, tool, or error event for ops inspection."""

    model_config = ConfigDict(extra="forbid")

    event_id: int
    conversation_id: int
    session_reference: str
    event_type: str
    event_status: str
    input_summary: str | None = None
    output_summary: str | None = None
    error_code: str | None = None
    duration_ms: int | None = None
    created_at: datetime


class OpsCaseSummary(BaseModel):
    """Read-only simulated dispute case summary for operational lists."""

    model_config = ConfigDict(extra="forbid")

    case_reference: str
    status: str
    is_simulated: bool
    simulation_notice: str = SIMULATION_NOTICE
    issue_category: str
    disputed_amount: Decimal | None = None
    currency: str | None = None
    confirmed_draft_version: int | None = None
    draft_reference: str | None = None
    conversation_id: int
    session_reference: str
    merchant: str | None = None
    transaction_reference: str | None = None
    created_at: datetime
    confirmed_at: datetime | None = None


class OpsCaseListResponse(BaseModel):
    """Paginated list of persisted simulated dispute cases."""

    model_config = ConfigDict(extra="forbid")

    simulation_notice: str = SIMULATION_NOTICE
    items: list[OpsCaseSummary]
    total: int
    limit: int
    offset: int
    has_more: bool


class OpsCaseDetailResponse(BaseModel):
    """Full read-only operational detail for a single simulated dispute case."""

    model_config = ConfigDict(extra="forbid")

    case_reference: str
    status: str
    is_simulated: bool
    simulation_notice: str = SIMULATION_NOTICE
    created_at: datetime
    confirmed_at: datetime | None = None
    conversation_id: int
    session_reference: str
    draft_id: int | None = None
    draft_reference: str | None = None
    confirmed_draft_version: int | None = None
    issue_category: str
    disputed_amount: Decimal | None = None
    currency: str | None = None
    requested_resolution: str | None = None
    explanation: str
    structured_summary: str | None = None
    transaction_snapshot: DraftTransactionSnapshot | None = None
    lifecycle_events: list[OpsEventItem] = Field(default_factory=list)


class OpsConversationSummary(BaseModel):
    """Read-only summary row for the operations conversation list."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: int
    session_reference: str
    current_state: str
    status: str
    is_terminal: bool
    created_at: datetime
    updated_at: datetime
    message_count: int
    event_count: int
    has_case: bool
    case_reference: str | None = None


class OpsConversationListResponse(BaseModel):
    """Paginated list of customer intake conversations."""

    model_config = ConfigDict(extra="forbid")

    items: list[OpsConversationSummary]
    total: int
    limit: int
    offset: int
    has_more: bool


class OpsMessageItem(BaseModel):
    """Sanitized conversation message preserving customer/assistant/system role."""

    model_config = ConfigDict(extra="forbid")

    message_id: int
    role: str
    content: str
    created_at: datetime


class OpsCandidateItem(BaseModel):
    """Persisted transaction candidate and search batch provenance."""

    model_config = ConfigDict(extra="forbid")

    candidate_id: int
    search_reference: str
    candidate_status: str
    match_score: Decimal
    match_reasons: list[str]
    transaction_reference: str
    merchant: str
    amount: Decimal
    currency: str
    payment_method: str
    transaction_date: datetime
    transaction_status: str
    created_at: datetime
    selected_at: datetime | None = None


class OpsDraftHistoryItem(BaseModel):
    """Persisted DisputeDraft revision with provenance (omits internal digest hashes)."""

    model_config = ConfigDict(extra="forbid")

    draft_id: int
    draft_reference: str | None = None
    draft_version: int
    status: str
    issue_category: str
    explanation: str
    structured_summary: str | None = None
    expected_outcome: str | None = None
    actual_outcome: str | None = None
    timeline_details: str | None = None
    merchant_contacted: bool | None = None
    merchant_contact_details: str | None = None
    refund_reversal_details: str | None = None
    requested_resolution: str | None = None
    missing_or_unknown_fields: list[str] = Field(default_factory=list)
    field_provenance: dict[str, Any] = Field(default_factory=dict)
    transaction_snapshot: DraftTransactionSnapshot | None = None
    created_at: datetime
    updated_at: datetime


class OpsConfirmationItem(BaseModel):
    """Confirmation lifecycle status without raw confirmation tokens or digest hashes."""

    model_config = ConfigDict(extra="forbid")

    confirmation_id: int
    draft_id: int
    draft_version: int
    status: str
    dispute_case_id: int | None = None
    created_at: datetime
    expires_at: datetime
    confirmed_at: datetime | None = None
    cancelled_at: datetime | None = None
    invalidated_at: datetime | None = None


class OpsConversationContextView(BaseModel):
    """Safe view of accumulated backend conversation context."""

    model_config = ConfigDict(extra="forbid")

    context_version: int
    issue_category: str | None = None
    merchant: str | None = None
    amount: Decimal | None = None
    currency: str | None = None
    transaction_date: str | None = None
    payment_method: str | None = None
    description: str | None = None
    fields_requiring_clarification: list[str] = Field(default_factory=list)
    field_provenance: dict[str, Any] = Field(default_factory=dict)
    latest_customer_message_id: int | None = None
    updated_at: datetime


class OpsProcessingRecordItem(BaseModel):
    """Sanitized message orchestration execution record without lease tokens or raw payloads."""

    model_config = ConfigDict(extra="forbid")

    process_id: int
    conversation_id: int
    session_reference: str
    message_id: int
    message_reference: str
    status: str
    attempt_count: int
    context_version: int | None = None
    response_type: str | None = None
    result_state: str | None = None
    assistant_message_id: int | None = None
    search_reference: str | None = None
    error_code: str | None = None
    processing_started_at: datetime | None = None
    lease_expires_at: datetime | None = None
    created_at: datetime
    completed_at: datetime | None = None


class OpsConversationDetailResponse(BaseModel):
    """Bounded read-only operations detail view for a conversation."""

    model_config = ConfigDict(extra="forbid")

    simulation_notice: str = SIMULATION_NOTICE
    conversation_id: int
    session_reference: str
    current_state: str
    status: str
    is_terminal: bool
    created_at: datetime
    updated_at: datetime
    extracted_context: OpsConversationContextView | None = None
    case: OpsCaseSummary | None = None
    messages: list[OpsMessageItem] = Field(default_factory=list)
    messages_total: int = 0
    messages_limit: int = 100
    messages_offset: int = 0
    messages_has_more: bool = False
    transaction_candidates: list[OpsCandidateItem] = Field(default_factory=list)
    transaction_candidates_total: int = 0
    transaction_candidates_has_more: bool = False
    draft_history: list[OpsDraftHistoryItem] = Field(default_factory=list)
    draft_history_total: int = 0
    draft_history_has_more: bool = False
    confirmations: list[OpsConfirmationItem] = Field(default_factory=list)
    confirmations_total: int = 0
    confirmations_has_more: bool = False
    events: list[OpsEventItem] = Field(default_factory=list)
    events_total: int = 0
    events_limit: int = 100
    events_offset: int = 0
    events_has_more: bool = False
    processing_records: list[OpsProcessingRecordItem] = Field(default_factory=list)
    processing_records_total: int = 0
    processing_records_has_more: bool = False


class OpsEventListResponse(BaseModel):
    """Paginated filtered event timeline for a single conversation."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: int
    session_reference: str
    items: list[OpsEventItem]
    total: int
    limit: int
    offset: int
    has_more: bool


class OpsGlobalEventListResponse(BaseModel):
    """Paginated global read-only list of agent events across conversations."""

    model_config = ConfigDict(extra="forbid")

    items: list[OpsEventItem]
    total: int
    limit: int
    offset: int
    has_more: bool


class OpsProcessingListResponse(BaseModel):
    """Paginated list of message orchestration processing records and failure summaries."""

    model_config = ConfigDict(extra="forbid")

    items: list[OpsProcessingRecordItem]
    total: int
    limit: int
    offset: int
    has_more: bool
