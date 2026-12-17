from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.sensitive_data import (
    detect_credential_solicitation,
    detect_sensitive_data,
)

VALID_EXTRACTED_PAYMENT_METHODS: frozenset[str] = frozenset({"UPI", "CARD"})
ALLOWED_MISSING_FIELDS: frozenset[str] = frozenset(
    {
        "merchant",
        "amount",
        "currency",
        "transaction_date",
        "payment_method",
        "description",
        "issue_details",
    }
)


class IssueCategory(str, Enum):
    """Controlled banking dispute issue categories."""

    FAILED_DEBIT = "FAILED_DEBIT"
    DUPLICATE_CHARGE = "DUPLICATE_CHARGE"
    UNAUTHORIZED_TRANSACTION = "UNAUTHORIZED_TRANSACTION"
    REFUND_NOT_RECEIVED = "REFUND_NOT_RECEIVED"
    INCORRECT_AMOUNT = "INCORRECT_AMOUNT"
    SERVICE_OR_GOODS_NOT_RECEIVED = "SERVICE_OR_GOODS_NOT_RECEIVED"
    UNKNOWN = "UNKNOWN"


ALLOWED_EXPLANATION_FIELDS: frozenset[str] = frozenset(
    {
        "issue_category",
        "customer_explanation",
        "expected_outcome",
        "actual_outcome",
        "timeline_details",
        "merchant_contacted",
        "merchant_contact_details",
        "refund_or_reversal_promised",
        "refund_reversal_details",
        "requested_resolution",
    }
)


def _clean_safe_text(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    if "\x00" in value:
        raise ValueError(f"{field_name} contains invalid control characters.")
    cleaned = " ".join(value.split()).strip()
    if not cleaned:
        return None
    if detect_sensitive_data(cleaned).found:
        raise ValueError(f"{field_name} must not contain sensitive credentials.")
    return cleaned


def _validate_confidence(value: float | None, field_name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not math.isfinite(value):
        raise ValueError(f"{field_name} must be a finite number between 0.0 and 1.0.")
    if value < 0.0 or value > 1.0:
        raise ValueError(f"{field_name} must be between 0.0 and 1.0.")
    return round(float(value), 4)


class ExtractedTransactionInfo(BaseModel):
    """Structured transaction hints extracted strictly from customer text."""

    model_config = ConfigDict(extra="forbid")

    merchant: str | None = Field(default=None, max_length=120)
    amount: Decimal | None = Field(default=None)
    currency: str | None = Field(default=None, max_length=3)
    transaction_date: date | None = Field(default=None)
    payment_method: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=200)

    @field_validator("merchant")
    @classmethod
    def validate_merchant(cls, value: str | None) -> str | None:
        return _clean_safe_text(value, "merchant")

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        return _clean_safe_text(value, "description")

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, value: object) -> Decimal | None:
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError("Extracted amount must be numeric.")
        try:
            dec = Decimal(str(value).strip()) if isinstance(value, str) else Decimal(value)  # type: ignore[arg-type]
        except Exception as exc:
            raise ValueError("Extracted amount must be a valid decimal.") from exc

        if not dec.is_finite():
            raise ValueError("Extracted amount must be finite.")
        if dec <= Decimal("0"):
            raise ValueError("Extracted amount must be positive when present.")
        if dec > Decimal("10000000.00"):
            raise ValueError("Extracted amount exceeds maximum bound.")
        exp = dec.as_tuple().exponent
        if isinstance(exp, int) and exp < -2:
            raise ValueError("Extracted amount cannot exceed 2 decimal places.")
        return dec.quantize(Decimal("0.01"))

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not cleaned:
            return None
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("Currency must be a 3-letter ISO alphabetic code.")
        return cleaned

    @field_validator("transaction_date", mode="before")
    @classmethod
    def validate_transaction_date(cls, value: object) -> date | None:
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError("Extracted transaction_date must be a valid ISO date.")
        if isinstance(value, datetime):
            parsed = value.date()
        elif isinstance(value, date):
            parsed = value
        elif isinstance(value, str):
            raw = value.strip()
            if not raw:
                return None
            try:
                parsed = date.fromisoformat(raw)
            except ValueError as exc:
                raise ValueError("Extracted transaction_date must use YYYY-MM-DD format.") from exc
        else:
            raise ValueError("Extracted transaction_date must be a valid ISO date.")

        if parsed.year < 2000 or parsed.year > 2100:
            raise ValueError("Extracted transaction_date year must be between 2000 and 2100.")
        return parsed

    @field_validator("payment_method")
    @classmethod
    def validate_payment_method(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if not normalized:
            return None
        if normalized not in VALID_EXTRACTED_PAYMENT_METHODS:
            raise ValueError("Extracted payment_method must be 'UPI' or 'CARD'.")
        return normalized


class FieldConfidence(BaseModel):
    """Language-extraction certainty per field (0.0-1.0); never fraud or identity probability."""

    model_config = ConfigDict(extra="forbid")

    merchant: float | None = Field(default=None)
    amount: float | None = Field(default=None)
    currency: float | None = Field(default=None)
    transaction_date: float | None = Field(default=None)
    payment_method: float | None = Field(default=None)
    description: float | None = Field(default=None)

    @field_validator(
        "merchant",
        "amount",
        "currency",
        "transaction_date",
        "payment_method",
        "description",
        mode="before",
    )
    @classmethod
    def validate_scores(cls, value: object, info: object) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError("Field confidence must be numeric.")
        try:
            num = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise ValueError("Field confidence must be a valid number.") from exc
        return _validate_confidence(num, str(getattr(info, "field_name", "confidence")))


class ConversationInterpretation(BaseModel):
    """Strict Pydantic-validated structured language interpretation returned by Gemini."""

    model_config = ConfigDict(extra="forbid")

    issue_category: IssueCategory
    extracted_transaction: ExtractedTransactionInfo
    issue_summary: str = Field(..., min_length=1, max_length=400)
    missing_fields: list[str] = Field(default_factory=list, max_length=7)
    suggested_question: str | None = Field(default=None, max_length=300)
    field_confidence: FieldConfidence
    overall_confidence: float
    requires_clarification: bool

    @field_validator("issue_summary")
    @classmethod
    def validate_issue_summary(cls, value: str) -> str:
        cleaned = _clean_safe_text(value, "issue_summary")
        if not cleaned:
            raise ValueError("issue_summary must not be empty.")
        return cleaned

    @field_validator("missing_fields")
    @classmethod
    def validate_missing_fields(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            cleaned = item.strip().lower()
            if cleaned not in ALLOWED_MISSING_FIELDS:
                raise ValueError(f"Unsupported missing_fields entry '{item}'.")
            if cleaned not in seen:
                normalized.append(cleaned)
                seen.add(cleaned)
        return normalized

    @field_validator("suggested_question")
    @classmethod
    def validate_suggested_question(cls, value: str | None) -> str | None:
        cleaned = _clean_safe_text(value, "suggested_question")
        if cleaned is not None and detect_credential_solicitation(cleaned):
            raise ValueError(
                "suggested_question must never request OTPs, PINs, CVVs, passwords, or card numbers."
            )
        return cleaned

    @field_validator("overall_confidence", mode="before")
    @classmethod
    def validate_overall_confidence(cls, value: object) -> float:
        if value is None or isinstance(value, bool):
            raise ValueError("overall_confidence must be a finite number between 0.0 and 1.0.")
        try:
            num = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise ValueError("overall_confidence must be numeric.") from exc
        validated = _validate_confidence(num, "overall_confidence")
        assert validated is not None
        return validated

    @model_validator(mode="after")
    def validate_clarification_consistency(self) -> ConversationInterpretation:
        if self.requires_clarification and self.suggested_question is None:
            raise ValueError(
                "suggested_question is required when requires_clarification is true."
            )
        if not self.requires_clarification:
            self.suggested_question = None
        return self


class InterpretMessageRequest(BaseModel):
    """Request payload referencing an existing persisted customer message to interpret."""

    model_config = ConfigDict(extra="forbid")

    message_id: int = Field(..., gt=0)


class InterpretMessageResponse(BaseModel):
    """Structured language interpretation response (never mutates state or creates cases)."""

    session_reference: str
    message_id: int
    current_state: str
    model: str
    confidence_note: str
    interpretation: ConversationInterpretation


class ExplanationFieldConfidence(BaseModel):
    """Language-extraction certainty per explanation field (0.0-1.0); qualitative only."""

    model_config = ConfigDict(extra="forbid")

    issue_category: float | None = Field(default=None)
    customer_explanation: float | None = Field(default=None)
    expected_outcome: float | None = Field(default=None)
    actual_outcome: float | None = Field(default=None)
    timeline_details: float | None = Field(default=None)
    merchant_contacted: float | None = Field(default=None)
    merchant_contact_details: float | None = Field(default=None)
    refund_reversal_details: float | None = Field(default=None)
    requested_resolution: float | None = Field(default=None)

    @field_validator(
        "issue_category",
        "customer_explanation",
        "expected_outcome",
        "actual_outcome",
        "timeline_details",
        "merchant_contacted",
        "merchant_contact_details",
        "refund_reversal_details",
        "requested_resolution",
        mode="before",
    )
    @classmethod
    def validate_scores(cls, value: object, info: object) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError("Explanation field confidence must be numeric.")
        try:
            num = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise ValueError("Explanation field confidence must be a valid number.") from exc
        return _validate_confidence(num, str(getattr(info, "field_name", "confidence")))


def _normalize_explanation_field_list(
    value: list[str],
    field_label: str,
) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for item in value:
        if "\x00" in item:
            raise ValueError(f"{field_label} contains invalid characters.")
        cleaned = item.strip().lower()
        if cleaned not in ALLOWED_EXPLANATION_FIELDS:
            raise ValueError(f"Unsupported {field_label} entry '{item}'.")
        if cleaned not in seen:
            normalized.append(cleaned)
            seen.add(cleaned)
    return normalized


class ExplanationInterpretation(BaseModel):
    """Strict Pydantic-validated structured explanation & draft-correction interpretation from Gemini."""

    model_config = ConfigDict(extra="forbid")

    issue_category: IssueCategory
    customer_explanation: str | None = Field(default=None, max_length=1000)
    structured_summary: str = Field(..., min_length=1, max_length=500)
    expected_outcome: str | None = Field(default=None, max_length=300)
    actual_outcome: str | None = Field(default=None, max_length=300)
    timeline_details: str | None = Field(default=None, max_length=300)
    merchant_contacted: bool | None = Field(default=None)
    merchant_contact_details: str | None = Field(default=None, max_length=300)
    refund_or_reversal_promised: bool | None = Field(default=None)
    refund_reversal_details: str | None = Field(default=None, max_length=300)
    requested_resolution: str | None = Field(default=None, max_length=300)
    unknown_fields: list[str] = Field(default_factory=list, max_length=10)
    rejected_fields: list[str] = Field(default_factory=list, max_length=10)
    is_correction: bool = False
    missing_information: list[str] = Field(default_factory=list, max_length=10)
    ambiguous_information: list[str] = Field(default_factory=list, max_length=10)
    suggested_question: str | None = Field(default=None, max_length=300)
    field_confidence: ExplanationFieldConfidence
    overall_confidence: float
    requires_clarification: bool

    @field_validator("structured_summary")
    @classmethod
    def validate_structured_summary(cls, value: str) -> str:
        cleaned = _clean_safe_text(value, "structured_summary")
        if not cleaned:
            raise ValueError("structured_summary must not be empty.")
        return cleaned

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
    def validate_optional_text_fields(cls, value: str | None, info: object) -> str | None:
        return _clean_safe_text(value, str(getattr(info, "field_name", "field")))

    @field_validator("unknown_fields")
    @classmethod
    def validate_unknown_fields(cls, value: list[str]) -> list[str]:
        return _normalize_explanation_field_list(value, "unknown_fields")

    @field_validator("rejected_fields")
    @classmethod
    def validate_rejected_fields(cls, value: list[str]) -> list[str]:
        return _normalize_explanation_field_list(value, "rejected_fields")

    @field_validator("missing_information")
    @classmethod
    def validate_missing_information(cls, value: list[str]) -> list[str]:
        return _normalize_explanation_field_list(value, "missing_information")

    @field_validator("ambiguous_information")
    @classmethod
    def validate_ambiguous_information(cls, value: list[str]) -> list[str]:
        return _normalize_explanation_field_list(value, "ambiguous_information")

    @field_validator("suggested_question")
    @classmethod
    def validate_suggested_question(cls, value: str | None) -> str | None:
        cleaned = _clean_safe_text(value, "suggested_question")
        if cleaned is not None and detect_credential_solicitation(cleaned):
            raise ValueError(
                "suggested_question must never request OTPs, PINs, CVVs, passwords, or card numbers."
            )
        return cleaned

    @field_validator("overall_confidence", mode="before")
    @classmethod
    def validate_overall_confidence(cls, value: object) -> float:
        if value is None or isinstance(value, bool):
            raise ValueError("overall_confidence must be a finite number between 0.0 and 1.0.")
        try:
            num = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise ValueError("overall_confidence must be numeric.") from exc
        validated = _validate_confidence(num, "overall_confidence")
        assert validated is not None
        return validated

    @model_validator(mode="after")
    def validate_clarification_consistency(self) -> ExplanationInterpretation:
        if self.requires_clarification and self.suggested_question is None:
            raise ValueError(
                "suggested_question is required when requires_clarification is true."
            )
        if not self.requires_clarification:
            self.suggested_question = None
        return self
