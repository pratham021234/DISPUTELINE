from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.draft import DraftTransactionSnapshot
from app.services.sensitive_data import detect_sensitive_data

_CONFIRMATION_REF_PATTERN = re.compile(r"^conf_[0-9a-f]{32}$")

SIMULATION_NOTICE = (
    "SIMULATION ONLY: This is a simulated DisputeLine intake record. "
    "No real banking system was contacted, and no financial reversal or transfer occurred."
)


class ConfirmationStatus(str, Enum):
    """Controlled lifecycle states for DisputeConfirmation."""

    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"
    INVALIDATED = "INVALIDATED"
    EXPIRED = "EXPIRED"


class DisputeCaseStatus(str, Enum):
    """Controlled simulated intake statuses for DisputeCase."""

    SUBMITTED = "SUBMITTED"
    OPEN = "OPEN"


class ConfirmationIntentResponse(BaseModel):
    """Authoritative confirmation summary returned once with the opaque confirmation reference."""

    confirmation_reference: str
    session_reference: str
    current_state: str
    status: ConfirmationStatus
    draft_reference: str | None = None
    draft_version: int
    draft_content_hash: str
    selected_transaction: DraftTransactionSnapshot
    issue_category: str
    customer_explanation: str
    structured_summary: str | None = None
    requested_resolution: str | None = None
    created_at: datetime
    expires_at: datetime
    is_simulated: bool = True
    simulation_notice: str = SIMULATION_NOTICE


class ConfirmationStatusResponse(BaseModel):
    """Customer-safe confirmation status without exposing raw confirmation references."""

    has_confirmation: bool
    session_reference: str
    current_state: str
    status: ConfirmationStatus | None = None
    draft_reference: str | None = None
    draft_version: int | None = None
    draft_content_hash: str | None = None
    created_at: datetime | None = None
    expires_at: datetime | None = None
    confirmed_at: datetime | None = None
    cancelled_at: datetime | None = None
    invalidated_at: datetime | None = None
    case_reference: str | None = None


class ConfirmationConfirmRequest(BaseModel):
    """Explicit confirmation submission containing the opaque confirmation reference."""

    model_config = ConfigDict(extra="forbid")

    confirmation_reference: str = Field(..., min_length=10, max_length=64)

    @field_validator("confirmation_reference")
    @classmethod
    def validate_confirmation_reference(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Invalid characters in confirmation_reference.")
        cleaned = value.strip()
        if not _CONFIRMATION_REF_PATTERN.match(cleaned):
            raise ValueError("Invalid confirmation_reference format.")
        return cleaned


class ConfirmationCancelRequest(BaseModel):
    """Optional confirmation cancellation request payload."""

    model_config = ConfigDict(extra="forbid")

    confirmation_reference: str | None = Field(default=None, min_length=10, max_length=64)
    reason: str | None = Field(default=None, max_length=240)

    @field_validator("confirmation_reference")
    @classmethod
    def validate_confirmation_reference(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if "\x00" in value:
            raise ValueError("Invalid characters in confirmation_reference.")
        cleaned = value.strip()
        if not _CONFIRMATION_REF_PATTERN.match(cleaned):
            raise ValueError("Invalid confirmation_reference format.")
        return cleaned

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split()).strip()
        if cleaned and detect_sensitive_data(cleaned).found:
            raise ValueError("Sensitive credentials must never be included in cancellation reasons.")
        return cleaned or None


class ConfirmationCancelResponse(BaseModel):
    """Response confirming safe, idempotent cancellation without case creation."""

    session_reference: str
    current_state: str
    status: ConfirmationStatus
    draft_version: int | None = None
    assistant_message: str
    case_created: bool = False


class DisputeCaseResponse(BaseModel):
    """Simulated dispute case returned strictly after valid customer confirmation."""

    case_reference: str
    session_reference: str
    account_reference: str
    current_state: str
    draft_reference: str | None = None
    confirmed_draft_version: int
    confirmed_content_hash: str
    selected_transaction: DraftTransactionSnapshot
    issue_category: str
    customer_explanation: str
    structured_summary: str | None = None
    requested_resolution: str | None = None
    disputed_amount: Decimal
    currency: str
    status: str
    is_simulated: bool = True
    simulation_notice: str = SIMULATION_NOTICE
    created_at: datetime
    confirmed_at: datetime
    assistant_message: str | None = None
