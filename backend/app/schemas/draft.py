










from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.understanding import IssueCategory
from app.services.sensitive_data import detect_sensitive_data


class DraftStatus(str, Enum):
    """Controlled lifecycle states for persisted DisputeDraft versions."""

    DRAFT = "DRAFT"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    INCOMPLETE = "INCOMPLETE"
    SUPERSEDED = "SUPERSEDED"


EDITABLE_DRAFT_FIELDS: frozenset[str] = frozenset(
    {
        "issue_category",
        "customer_explanation",
        "expected_outcome",
        "actual_outcome",
        "timeline_details",
        "merchant_contacted",
        "merchant_contact_details",
        "refund_reversal_details",
        "requested_resolution",
    }
)
OPTIONAL_UNKNOWN_ALLOWED_FIELDS: frozenset[str] = frozenset(
    {
        "expected_outcome",
        "actual_outcome",
        "timeline_details",
        "merchant_contacted",
        "merchant_contact_details",
        "refund_reversal_details",
        "requested_resolution",
    }
)


class DraftTransactionSnapshot(BaseModel):
    """Immutable snapshot of the backend-verified selected synthetic transaction."""

    model_config = ConfigDict(extra="forbid")

    transaction_reference: str
    merchant: str
    amount: Decimal
    currency: str
    payment_method: str
    transaction_date: datetime
    status: str
    description: str


class DisputeDraftResponse(BaseModel):
    """Customer-safe structured dispute draft payload for review and corrections."""

    draft_id: int
    draft_reference: str | None = None
    session_reference: str
    current_state: str
    selected_transaction: DraftTransactionSnapshot
    issue_category: str
    customer_explanation: str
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
    draft_version: int
    status: str
    content_hash: str | None = None
    created_at: datetime
    updated_at: datetime


class DraftCorrectionRequest(BaseModel):
    """Validated customer correction payload modifying editable draft fields with optimistic CAS."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(..., ge=1)
    expected_content_hash: str | None = Field(default=None, min_length=64, max_length=64)
    issue_category: IssueCategory | None = None
    customer_explanation: str | None = Field(default=None, max_length=1500)
    expected_outcome: str | None = Field(default=None, max_length=300)
    actual_outcome: str | None = Field(default=None, max_length=300)
    timeline_details: str | None = Field(default=None, max_length=300)
    merchant_contacted: bool | None = None
    merchant_contact_details: str | None = Field(default=None, max_length=300)
    refund_reversal_details: str | None = Field(default=None, max_length=300)
    requested_resolution: str | None = Field(default=None, max_length=300)
    clear_fields: list[str] = Field(default_factory=list, max_length=9)
    mark_unknown_fields: list[str] = Field(default_factory=list, max_length=7)

    @field_validator("expected_content_hash")
    @classmethod
    def validate_expected_hash(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if len(cleaned) != 64 or any(ch not in "0123456789abcdef" for ch in cleaned):
            raise ValueError("expected_content_hash must be a valid 64-char SHA-256 hex digest.")
        return cleaned

    @field_validator("issue_category")
    @classmethod
    def validate_issue_category(cls, value: IssueCategory | None) -> IssueCategory | None:
        if value == IssueCategory.UNKNOWN:
            raise ValueError("issue_category cannot be set to UNKNOWN during draft correction.")
        return value

    @field_validator(
        "customer_explanation",
        "expected_outcome",
        "actual_outcome",
        "timeline_details",
        "merchant_contact_details",
        "refund_reversal_details",
        "requested_resolution",
    )
    @classmethod
    def validate_safe_text_fields(cls, value: str | None, info: object) -> str | None:
        if value is None:
            return None
        if "\x00" in value:
            raise ValueError("Text contains invalid control characters.")
        cleaned = " ".join(value.split()).strip()
        if not cleaned:
            raise ValueError(
                f"{getattr(info, 'field_name', 'field')} cannot be empty; use clear_fields to remove a field."
            )
        if detect_sensitive_data(cleaned).found:
            raise ValueError("Sensitive credentials must never be included in draft corrections.")
        return cleaned

    @field_validator("clear_fields")
    @classmethod
    def validate_clear_fields(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            cleaned = item.strip().lower()
            if cleaned not in EDITABLE_DRAFT_FIELDS:
                raise ValueError(
                    f"Field '{item}' cannot be cleared or is immutable."
                )
            if cleaned not in seen:
                normalized.append(cleaned)
                seen.add(cleaned)
        return normalized

    @field_validator("mark_unknown_fields")
    @classmethod
    def validate_mark_unknown_fields(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            cleaned = item.strip().lower()
            if cleaned not in OPTIONAL_UNKNOWN_ALLOWED_FIELDS:
                raise ValueError(
                    f"Field '{item}' cannot be marked as unknown."
                )
            if cleaned not in seen:
                normalized.append(cleaned)
                seen.add(cleaned)
        return normalized

    @model_validator(mode="after")
    def validate_non_empty_correction(self) -> DraftCorrectionRequest:
        has_scalar = any(
            getattr(self, fname) is not None for fname in EDITABLE_DRAFT_FIELDS
        )
        if not has_scalar and not self.clear_fields and not self.mark_unknown_fields:
            raise ValueError(
                "At least one editable field, clear_fields, or mark_unknown_fields entry must be provided."
            )
        overlap_clear_unknown = set(self.clear_fields) & set(self.mark_unknown_fields)
        if overlap_clear_unknown:
            raise ValueError(
                "A field cannot appear in both clear_fields and mark_unknown_fields."
            )
        for fname in EDITABLE_DRAFT_FIELDS:
            if getattr(self, fname) is not None and (
                fname in self.clear_fields or fname in self.mark_unknown_fields
            ):
                raise ValueError(
                    f"Field '{fname}' cannot be both set and cleared/marked unknown in the same request."
                )
        return self


class DraftCorrectionResponse(BaseModel):
    """Structured response after applying a validated customer correction to a draft."""

    session_reference: str
    current_state: str
    draft: DisputeDraftResponse
    assistant_message: str
    is_complete: bool
    version_created: bool = True
    missing_fields: list[str] = Field(default_factory=list)


class ExplanationWorkflowStatusResponse(BaseModel):
    """Read-only summary of current explanation collection and active draft readiness."""

    session_reference: str
    current_state: str
    has_selected_transaction: bool
    selected_transaction: DraftTransactionSnapshot | None = None
    collected_explanation: dict[str, Any] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    unknown_fields: list[str] = Field(default_factory=list)
    field_provenance: dict[str, Any] = Field(default_factory=dict)
    is_draft_ready: bool
    active_draft_version: int | None = None
    active_draft_status: str | None = None
