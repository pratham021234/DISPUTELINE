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
