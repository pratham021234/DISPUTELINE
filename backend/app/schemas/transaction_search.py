from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.sensitive_data import detect_sensitive_data

VALID_PAYMENT_METHODS: frozenset[str] = frozenset({"UPI", "CARD"})


def _validate_optional_text(value: str | None, field_label: str) -> str | None:
    if value is None:
        return None
    if "\x00" in value:
        raise ValueError(f"{field_label} contains invalid control characters.")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_label} cannot be blank when provided.")
    if detect_sensitive_data(cleaned).found:
        raise ValueError(
            f"{field_label} must not contain sensitive credentials or full card numbers."
        )
    return cleaned


class TransactionSearchRequest(BaseModel):
    """Structured transaction discovery criteria submitted by the customer."""

    model_config = ConfigDict(extra="forbid")

    merchant: str | None = Field(default=None, max_length=120)
    amount: Decimal | None = Field(default=None)
    transaction_date: date | None = Field(default=None)
    payment_method: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=200)

    @field_validator("merchant")
    @classmethod
    def validate_merchant(cls, value: str | None) -> str | None:
        return _validate_optional_text(value, "Merchant")

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        return _validate_optional_text(value, "Description")

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, value: object) -> Decimal | None:
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError("Amount must be a positive numeric value.")
        try:
            dec = Decimal(str(value).strip()) if isinstance(value, str) else Decimal(value)  # type: ignore[arg-type]
        except Exception as exc:
            raise ValueError("Amount must be a valid decimal number.") from exc

        if not dec.is_finite():
            raise ValueError("Amount must be finite.")
        if dec <= Decimal("0"):
            raise ValueError("Amount must be greater than zero.")
        if dec > Decimal("10000000.00"):
            raise ValueError("Amount exceeds maximum supported synthetic search bound.")
        exp = dec.as_tuple().exponent
        if isinstance(exp, int) and exp < -2:
            raise ValueError("Amount cannot have more than 2 decimal places.")
        return dec.quantize(Decimal("0.01"))

    @field_validator("transaction_date", mode="before")
    @classmethod
    def validate_transaction_date(cls, value: object) -> date | None:
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError("Transaction date must be a valid ISO date.")
        if isinstance(value, datetime):
            parsed = value.date()
        elif isinstance(value, date):
            parsed = value
        elif isinstance(value, str):
            raw = value.strip()
            if not raw:
                raise ValueError("Transaction date cannot be blank when provided.")
            try:
                parsed = date.fromisoformat(raw)
            except ValueError:
                try:
                    parsed = datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
                except ValueError as exc:
                    raise ValueError(
                        "Transaction date must be in ISO format (YYYY-MM-DD)."
                    ) from exc
        else:
            raise ValueError("Transaction date must be a valid ISO date.")

        if parsed.year < 2000 or parsed.year > 2100:
            raise ValueError("Transaction date year must be between 2000 and 2100.")
        return parsed

    @field_validator("payment_method")
    @classmethod
    def validate_payment_method(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("Payment method cannot be blank when provided.")
        if normalized not in VALID_PAYMENT_METHODS:
            raise ValueError("Payment method must be 'UPI' or 'CARD'.")
        return normalized

    @model_validator(mode="after")
    def require_at_least_one_criterion(self) -> TransactionSearchRequest:
        if (
            self.merchant is None
            and self.amount is None
            and self.transaction_date is None
            and self.payment_method is None
            and self.description is None
        ):
            raise ValueError(
                "At least one search criterion (merchant, amount, transaction_date, "
                "payment_method, or description) must be provided."
            )
        return self


class TransactionCandidateResponse(BaseModel):
    """Public candidate summary presented for explicit customer selection."""

    candidate_id: int
    transaction_reference: str
    merchant: str
    amount: Decimal
    currency: str
    payment_method: str
    transaction_date: datetime
    status: str
    match_score: Decimal
    match_reasons: list[str]


class TransactionSearchResponse(BaseModel):
    """Response payload for transaction discovery within an owned conversation."""

    session_reference: str
    current_state: str
    search_reference: str
    candidate_count: int
    candidates: list[TransactionCandidateResponse]
    message: str


class TransactionSelectRequest(BaseModel):
    """Customer selection referencing an offered candidate from a specific search batch."""

    model_config = ConfigDict(extra="forbid")

    search_reference: str = Field(..., min_length=1, max_length=64)
    candidate_id: int = Field(..., gt=0)

    @field_validator("search_reference")
    @classmethod
    def validate_search_reference(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("search_reference cannot be blank.")
        return cleaned


class SelectedTransactionSummary(BaseModel):
    """Safe transaction summary returned after verified candidate selection."""

    transaction_reference: str
    merchant: str
    amount: Decimal
    currency: str
    payment_method: str
    transaction_date: datetime
    status: str


class TransactionSelectResponse(BaseModel):
    """Response payload confirming verified transaction selection and state transition."""

    session_reference: str
    current_state: str
    search_reference: str
    selected_candidate_id: int
    transaction: SelectedTransactionSummary
