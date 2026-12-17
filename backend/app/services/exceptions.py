from __future__ import annotations

from typing import Any


class DisputeLineError(Exception):
    """Base structured domain exception mapped cleanly to HTTP error responses."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        status_code: int,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


class DemoAccountNotFoundError(DisputeLineError):
    """Raised when the required synthetic demo account is not present in storage."""

    def __init__(self, account_reference: str) -> None:
        super().__init__(
            code="DEMO_ACCOUNT_NOT_FOUND",
            message="The synthetic demo account is not initialized.",
            status_code=503,
            details={"account_reference": account_reference},
        )


class ConversationNotFoundError(DisputeLineError):
    """Raised when a session reference does not resolve to an owned conversation."""

    def __init__(self) -> None:
        super().__init__(
            code="CONVERSATION_NOT_FOUND",
            message="Conversation session was not found.",
            status_code=404,
        )


class ConversationTerminalError(DisputeLineError):
    """Raised when an operation is attempted on a completed or cancelled conversation."""

    def __init__(self, current_state: str) -> None:
        super().__init__(
            code="CONVERSATION_TERMINAL_STATE",
            message=f"Conversation is in terminal state '{current_state}' and cannot accept new messages.",
            status_code=409,
            details={"current_state": current_state},
        )


class InvalidStateTransitionError(DisputeLineError):
    """Raised when a requested conversation state transition violates state-machine rules."""

    def __init__(self, from_state: str, to_state: str, reason: str) -> None:
        super().__init__(
            code="INVALID_STATE_TRANSITION",
            message=reason,
            status_code=409,
            details={"from_state": from_state, "to_state": to_state},
        )


class MessageValidationError(DisputeLineError):
    """Raised when customer message input fails role, emptiness, or length validation."""

    def __init__(self, message: str, *, error_code: str = "MESSAGE_VALIDATION_FAILED") -> None:
        super().__init__(
            code=error_code,
            message=message,
            status_code=422,
        )


class TransactionSearchValidationError(DisputeLineError):
    """Raised when transaction search criteria are invalid, empty, or contain secrets."""

    def __init__(self, message: str, *, error_code: str = "INVALID_SEARCH_CRITERIA") -> None:
        super().__init__(
            code=error_code,
            message=message,
            status_code=422,
        )


class CandidateSelectionError(DisputeLineError):
    """Raised when candidate selection fails ownership, batch, or state validation."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "INVALID_CANDIDATE_SELECTION",
        status_code: int = 409,
    ) -> None:
        super().__init__(
            code=error_code,
            message=message,
            status_code=status_code,
        )


class MessageNotFoundError(DisputeLineError):
    """Raised when a message ID does not belong to the owned conversation."""

    def __init__(self) -> None:
        super().__init__(
            code="MESSAGE_NOT_FOUND",
            message="Conversation message was not found.",
            status_code=404,
        )


class GeminiConfigurationError(DisputeLineError):
    """Raised when Gemini interpretation is requested without a configured API key or model."""

    def __init__(self, message: str = "AI interpretation service is not configured.") -> None:
        super().__init__(
            code="GEMINI_NOT_CONFIGURED",
            message=message,
            status_code=503,
        )


class GeminiTimeoutError(DisputeLineError):
    """Raised when the Gemini API request exceeds the configured timeout."""

    def __init__(self) -> None:
        super().__init__(
            code="GEMINI_TIMEOUT",
            message="AI interpretation service timed out. Please try again.",
            status_code=504,
        )


class GeminiRateLimitError(DisputeLineError):
    """Raised when the Gemini API rejects requests due to rate limiting or quota."""

    def __init__(self) -> None:
        super().__init__(
            code="GEMINI_RATE_LIMITED",
            message="AI interpretation service is temporarily rate-limited. Please retry shortly.",
            status_code=503,
        )


class GeminiServiceError(DisputeLineError):
    """Raised when the Gemini API fails due to upstream or network errors."""

    def __init__(self) -> None:
        super().__init__(
            code="GEMINI_SERVICE_UNAVAILABLE",
            message="AI interpretation service is currently unavailable.",
            status_code=503,
        )


class ModelOutputValidationError(DisputeLineError):
    """Raised when Gemini output is malformed or fails strict Pydantic/safety validation."""

    def __init__(
        self,
        message: str = "AI interpretation service returned an invalid structured response.",
    ) -> None:
        super().__init__(
            code="INVALID_MODEL_OUTPUT",
            message=message,
            status_code=502,
        )


class MessageProcessingConflictError(DisputeLineError):
    """Raised when another request is actively processing the same message."""

    def __init__(self) -> None:
        super().__init__(
            code="MESSAGE_PROCESSING_IN_PROGRESS",
            message="This message is currently being processed. Please retry shortly.",
            status_code=409,
        )


class ProcessLeaseExpiredError(DisputeLineError):
    """Raised when a worker loses or exceeds its processing lease before completing persistence."""

    def __init__(self) -> None:
        super().__init__(
            code="ORCHESTRATION_LEASE_EXPIRED",
            message="Message processing lease expired before persistence could complete.",
            status_code=409,
        )


class DraftNotFoundError(DisputeLineError):
    """Raised when an owned conversation does not yet have an active dispute draft."""

    def __init__(self) -> None:
        super().__init__(
            code="DRAFT_NOT_FOUND",
            message="No dispute draft has been prepared for this conversation yet.",
            status_code=404,
        )


class DraftOperationError(DisputeLineError):
    """Raised when draft preparation or correction violates workflow or immutability invariants."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "INVALID_DRAFT_OPERATION",
        status_code: int = 409,
    ) -> None:
        super().__init__(
            code=error_code,
            message=message,
            status_code=status_code,
        )


class DraftVersionConflictError(DisputeLineError):
    """Raised when a draft correction targets a stale version or concurrent edit wins first."""

    def __init__(
        self,
        *,
        expected_version: int,
        current_version: int | None = None,
    ) -> None:
        details: dict[str, Any] = {"expected_version": expected_version}
        if current_version is not None:
            details["current_version"] = current_version
        super().__init__(
            code="STALE_DRAFT_VERSION",
            message=(
                f"Dispute draft version {expected_version} is stale; refresh the latest draft "
                "before applying further corrections."
            ),
            status_code=409,
            details=details,
        )


class ConfirmationNotFoundError(DisputeLineError):
    """Raised when an owned conversation has no matching confirmation record."""

    def __init__(
        self,
        message: str = "Confirmation record was not found for this conversation.",
    ) -> None:
        super().__init__(
            code="CONFIRMATION_NOT_FOUND",
            message=message,
            status_code=404,
        )


class ConfirmationConflictError(DisputeLineError):
    """Raised when confirmation state, draft binding, expiry, or ownership conflicts."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "CONFIRMATION_CONFLICT",
        status_code: int = 409,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            code=error_code,
            message=message,
            status_code=status_code,
            details=details,
        )


class CaseNotFoundError(DisputeLineError):
    """Raised when an owned conversation does not have a simulated dispute case yet."""

    def __init__(self) -> None:
        super().__init__(
            code="CASE_NOT_FOUND",
            message="No dispute case has been created for this conversation yet.",
            status_code=404,
        )


class OpsConfigurationError(DisputeLineError):
    """Raised when Operations Console endpoints are called without a configured OPS_API_KEY."""

    def __init__(self) -> None:
        super().__init__(
            code="OPS_NOT_CONFIGURED",
            message="Operations access is not configured on the backend.",
            status_code=503,
        )


class OpsUnauthorizedError(DisputeLineError):
    """Raised with a uniform response when Operations Bearer credentials are missing or invalid."""

    def __init__(self) -> None:
        super().__init__(
            code="OPS_UNAUTHORIZED",
            message="Operations authorization required.",
            status_code=401,
        )


class OpsValidationError(DisputeLineError):
    """Raised when Operations query filter or pagination inputs are invalid."""

    def __init__(self, message: str, *, error_code: str = "INVALID_OPS_QUERY") -> None:
        super().__init__(
            code=error_code,
            message=message,
            status_code=422,
        )
