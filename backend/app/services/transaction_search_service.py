from __future__ import annotations

import re
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from difflib import SequenceMatcher
from typing import NoReturn

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from app.core.config import Settings, get_settings
from app.models.base import utc_now
from app.models.conversation import Conversation
from app.models.transaction import Transaction
from app.models.transaction_candidate import TransactionCandidate
from app.schemas.transaction_search import TransactionSearchRequest
from app.services.conversation_state_machine import (
    TERMINAL_STATES,
    ConversationState,
    ConversationStateMachine,
)
from app.services.event_service import EventService, EventStatus, EventType
from app.services.exceptions import (
    CandidateSelectionError,
    ConversationTerminalError,
    DisputeLineError,
    InvalidStateTransitionError,
    TransactionSearchValidationError,
)
from app.services.message_service import MessageService

# Bounded query size to avoid loading unbounded transaction tables into memory.
SQL_PREFILTER_LIMIT = 200
SQL_BROAD_DATE_WINDOW_DAYS = 30

# Deterministic scoring weights (normalized to 0.00 - 100.00 over supplied criteria).
WEIGHT_MERCHANT = Decimal("40.00")
WEIGHT_AMOUNT = Decimal("30.00")
WEIGHT_DATE = Decimal("15.00")
WEIGHT_PAYMENT_METHOD = Decimal("10.00")
WEIGHT_DESCRIPTION = Decimal("5.00")
PAYMENT_METHOD_CONFLICT_PENALTY = Decimal("15.00")

# Minimum normalization denominators when only supporting criteria are supplied
# so description-only or description+payment_method never normalize to 100.00.
SUPPORTING_ONLY_DESCRIPTION_DENOMINATOR = Decimal("10.00")
SUPPORTING_ONLY_COMBINED_DENOMINATOR = Decimal("25.00")
MIN_DISTINCTIVE_DESCRIPTION_TOKEN_LEN = 4

# Generic banking/transaction words that carry insufficient standalone identifying signal.
_GENERIC_DESCRIPTION_TERMS: frozenset[str] = frozenset(
    {
        "amount",
        "attempt",
        "bank",
        "bill",
        "card",
        "charge",
        "charged",
        "checkout",
        "credit",
        "debit",
        "debited",
        "duplicate",
        "failed",
        "fee",
        "money",
        "online",
        "order",
        "paid",
        "pay",
        "payment",
        "payments",
        "pending",
        "plan",
        "purchase",
        "refund",
        "swipe",
        "synthetic",
        "transaction",
        "transfer",
        "upi",
    }
)

_TERMINAL_STATE_VALUES: frozenset[str] = frozenset(state.value for state in TERMINAL_STATES)
_SEARCHABLE_STATES: frozenset[str] = frozenset(
    {
        ConversationState.ISSUE_COLLECTION.value,
        ConversationState.TRANSACTION_SELECTION.value,
    }
)


@dataclass(frozen=True)
class ScoredCandidate:
    """Internal ranked candidate pairing a real DB transaction with score and reasons."""

    transaction: Transaction
    match_score: Decimal
    match_reasons: list[str]


def _tokenize(value: str) -> list[str]:
    return [tok for tok in re.split(r"[^a-z0-9]+", value.lower()) if tok]


def _generate_search_reference() -> str:
    return f"srch_{secrets.token_urlsafe(16)}"


def _distinctive_description_tokens(description: str) -> list[str]:
    return [
        tok
        for tok in _tokenize(description)
        if len(tok) >= MIN_DISTINCTIVE_DESCRIPTION_TOKEN_LEN
        and tok not in _GENERIC_DESCRIPTION_TERMS
    ]


def assess_search_signal_sufficiency(criteria: TransactionSearchRequest) -> None:
    """Ensure criteria contain enough identifying signal before searching transactions."""
    has_primary = any(
        field is not None
        for field in (
            criteria.merchant,
            criteria.amount,
            criteria.transaction_date,
        )
    )
    if has_primary:
        return

    if criteria.description is None:
        raise TransactionSearchValidationError(
            "Payment method alone cannot identify a transaction. Please provide a merchant, "
            "amount, or approximate transaction date.",
            error_code="INSUFFICIENT_SEARCH_CRITERIA",
        )

    if not _distinctive_description_tokens(criteria.description):
        raise TransactionSearchValidationError(
            "Search criteria are too generic to identify a transaction. Please include a merchant, "
            "amount, approximate transaction date, or more specific details.",
            error_code="INSUFFICIENT_SEARCH_CRITERIA",
        )


def _score_merchant(query_merchant: str, tx_merchant: str) -> tuple[Decimal, str | None]:
    q_norm = " ".join(query_merchant.lower().split())
    tx_norm = " ".join(tx_merchant.lower().split())

    if q_norm == tx_norm:
        return WEIGHT_MERCHANT, "Exact merchant match."

    q_tokens = _tokenize(q_norm)
    tx_tokens = _tokenize(tx_norm)

    if len(q_norm) >= 3 and (q_norm in tx_norm or tx_norm in q_norm):
        return Decimal("32.00"), "Partial merchant name match."

    if len(q_norm) < 3:
        if q_norm in tx_tokens:
            return Decimal("32.00"), "Partial merchant name match."
        return Decimal("0.00"), None

    full_ratio = SequenceMatcher(None, q_norm, tx_norm).ratio()

    best_token_ratio = 0.0
    if q_tokens and tx_tokens:
        token_scores: list[float] = []
        for qt in q_tokens:
            best_for_qt = max(SequenceMatcher(None, qt, tt).ratio() for tt in tx_tokens)
            token_scores.append(best_for_qt)
        best_token_ratio = sum(token_scores) / len(token_scores)

    # Blend token similarity with full-string similarity so typos on a single word match
    # while exact suffix matches still break ties higher.
    blended_ratio = (
        max(full_ratio, best_token_ratio) * 0.75 + full_ratio * 0.25
        if len(q_tokens) == 1
        else max(full_ratio, best_token_ratio * 0.90)
    )

    if blended_ratio >= 0.70:
        pts = (Decimal(str(round(blended_ratio, 4))) * Decimal("34.00")).quantize(Decimal("0.01"))
        return pts, "Similar merchant name (approximate spelling match)."

    if blended_ratio >= 0.55:
        pts = (Decimal(str(round(blended_ratio, 4))) * Decimal("20.00")).quantize(Decimal("0.01"))
        return pts, "Weak merchant name similarity."

    return Decimal("0.00"), None


def _score_amount(query_amount: Decimal, tx_amount: Decimal) -> tuple[Decimal, str | None]:
    diff = abs(tx_amount - query_amount)
    if diff == Decimal("0.00"):
        return WEIGHT_AMOUNT, "Amount matches exactly."

    close_tol = max(Decimal("5.00"), (query_amount * Decimal("0.05")).quantize(Decimal("0.01")))
    if diff <= close_tol:
        return Decimal("24.00"), "Approximate amount match (within 5% / 5.00)."

    moderate_tol = max(Decimal("15.00"), (query_amount * Decimal("0.15")).quantize(Decimal("0.01")))
    if diff <= moderate_tol:
        return Decimal("15.00"), "Approximate amount match (within 15% / 15.00)."

    return Decimal("0.00"), None


def _score_date(
    query_date: object,
    tx_datetime: object,
    tolerance_days: int,
) -> tuple[Decimal, str | None]:
    # tx_datetime is timezone-aware UTC datetime; compare calendar dates in UTC.
    tx_date = tx_datetime.date()  # type: ignore[attr-defined]
    delta = (tx_date - query_date).days  # type: ignore[operator]
    abs_delta = abs(delta)

    if abs_delta == 0:
        return WEIGHT_DATE, "Transaction occurred on the reported date."

    direction = "after" if delta > 0 else "before"
    day_word = "day" if abs_delta == 1 else "days"

    if abs_delta == 1 and tolerance_days >= 1:
        return Decimal("12.00"), f"Transaction occurred 1 day {direction} the reported date."
    if abs_delta <= 3 and tolerance_days >= abs_delta:
        return Decimal("9.00"), f"Transaction occurred {abs_delta} {day_word} {direction} the reported date."
    if abs_delta <= tolerance_days:
        return Decimal("5.00"), f"Transaction occurred {abs_delta} {day_word} {direction} the reported date."

    return Decimal("0.00"), None


def _score_description(query_desc: str, tx_desc: str) -> tuple[Decimal, str | None]:
    q_norm = " ".join(query_desc.lower().split())
    tx_norm = " ".join(tx_desc.lower().split())
    if q_norm in tx_norm:
        return WEIGHT_DESCRIPTION, "Transaction description matches supporting context."

    q_tokens = set(_tokenize(q_norm))
    tx_tokens = set(_tokenize(tx_norm))
    if not q_tokens or not tx_tokens:
        return Decimal("0.00"), None

    overlap = len(q_tokens & tx_tokens) / len(q_tokens)
    if overlap >= 0.35:
        pts = (Decimal(str(round(overlap, 4))) * WEIGHT_DESCRIPTION).quantize(Decimal("0.01"))
        return pts, "Transaction description partially aligns with reported context."
    return Decimal("0.00"), None


def score_transaction(
    criteria: TransactionSearchRequest,
    tx: Transaction,
    *,
    date_tolerance_days: int,
) -> ScoredCandidate | None:
    """Compute a deterministic, bounded [0, 100] match score and transparent reasons."""
    earned = Decimal("0.00")
    possible = Decimal("0.00")
    reasons: list[str] = []
    positive_non_method_signal = False

    if criteria.merchant is not None:
        possible += WEIGHT_MERCHANT
        pts, reason = _score_merchant(criteria.merchant, tx.merchant)
        earned += pts
        if reason:
            reasons.append(reason)
            positive_non_method_signal = True

    if criteria.amount is not None:
        possible += WEIGHT_AMOUNT
        pts, reason = _score_amount(criteria.amount, tx.amount)
        earned += pts
        if reason:
            reasons.append(reason)
            positive_non_method_signal = True

    if criteria.transaction_date is not None:
        possible += WEIGHT_DATE
        pts, reason = _score_date(
            criteria.transaction_date,
            tx.transaction_date,
            date_tolerance_days,
        )
        earned += pts
        if reason:
            reasons.append(reason)
            positive_non_method_signal = True

    if criteria.description is not None:
        possible += WEIGHT_DESCRIPTION
        pts, reason = _score_description(criteria.description, tx.description)
        earned += pts
        if reason:
            reasons.append(reason)
            positive_non_method_signal = True

    if criteria.payment_method is not None:
        possible += WEIGHT_PAYMENT_METHOD
        if tx.payment_method.upper() == criteria.payment_method:
            earned += WEIGHT_PAYMENT_METHOD
            reasons.append(f"Payment method matches ({tx.payment_method}).")
        else:
            earned -= PAYMENT_METHOD_CONFLICT_PENALTY
            reasons.append(
                f"Payment method differs from reported method "
                f"(transaction {tx.payment_method} vs reported {criteria.payment_method})."
            )

    if possible <= Decimal("0.00"):
        return None

    # If the user supplied primary details (merchant/amount/date/description) and NONE of them
    # matched at all, do not surface unrelated rows solely from payment_method agreement.
    has_non_method_criteria = any(
        field is not None
        for field in (
            criteria.merchant,
            criteria.amount,
            criteria.transaction_date,
            criteria.description,
        )
    )
    if has_non_method_criteria and not positive_non_method_signal:
        return None

    has_primary = any(
        field is not None
        for field in (
            criteria.merchant,
            criteria.amount,
            criteria.transaction_date,
        )
    )
    effective_possible = possible
    if not has_primary:
        # Keep supporting-only matches honestly below primary-identifier confidence.
        floor = (
            SUPPORTING_ONLY_COMBINED_DENOMINATOR
            if criteria.payment_method is not None
            else SUPPORTING_ONLY_DESCRIPTION_DENOMINATOR
        )
        effective_possible = max(possible, floor)

    clamped_earned = max(Decimal("0.00"), earned)
    normalized = ((clamped_earned / effective_possible) * Decimal("100.00")).quantize(
        Decimal("0.01")
    )
    normalized = min(Decimal("100.00"), max(Decimal("0.00"), normalized))
    return ScoredCandidate(
        transaction=tx,
        match_score=normalized,
        match_reasons=reasons,
    )


class TransactionSearchService:
    """Account-scoped deterministic transaction discovery and candidate selection service."""

    @staticmethod
    def _record_validation_failure_and_raise(
        db: Session,
        *,
        conversation_id: int,
        input_summary: str,
        output_summary: str,
        exc: DisputeLineError,
    ) -> NoReturn:
        db.rollback()
        EventService.record_event(
            db,
            conversation_id=conversation_id,
            event_type=EventType.VALIDATION_FAILED,
            event_status=EventStatus.FAILED,
            input_summary=input_summary,
            output_summary=output_summary,
            error_code=exc.code,
        )
        db.commit()
        raise exc

    @classmethod
    def _fetch_scoped_transactions(
        cls,
        db: Session,
        *,
        account_id: int,
        criteria: TransactionSearchRequest,
    ) -> list[Transaction]:
        stmt = select(Transaction).where(Transaction.account_id == account_id)

        # Apply a generous bounded date pre-filter in SQL only when transaction_date is supplied
        # without merchant/description so fuzzy merchant searches are never prematurely excluded.
        if (
            criteria.transaction_date is not None
            and criteria.merchant is None
            and criteria.description is None
        ):
            anchor = datetime(
                criteria.transaction_date.year,
                criteria.transaction_date.month,
                criteria.transaction_date.day,
                tzinfo=timezone.utc,
            )
            start_dt = anchor - timedelta(days=SQL_BROAD_DATE_WINDOW_DAYS)
            end_dt = anchor + timedelta(days=SQL_BROAD_DATE_WINDOW_DAYS + 1)
            stmt = stmt.where(
                Transaction.transaction_date >= start_dt,
                Transaction.transaction_date < end_dt,
            )

        stmt = stmt.order_by(Transaction.transaction_date.desc(), Transaction.id.asc()).limit(
            SQL_PREFILTER_LIMIT
        )
        return list(db.scalars(stmt).all())

    @classmethod
    def search_transactions(
        cls,
        db: Session,
        conversation: Conversation,
        criteria: TransactionSearchRequest,
        *,
        app_settings: Settings | None = None,
        commit: bool = True,
    ) -> tuple[str, list[TransactionCandidate]]:
        """Search the conversation's authorized account, persist candidates, and advance state."""
        started = time.perf_counter()
        resolved_settings = app_settings or get_settings()

        if conversation.current_state in _TERMINAL_STATE_VALUES:
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary="transaction_search_request",
                output_summary=f"Rejected search in terminal state '{conversation.current_state}'",
                exc=ConversationTerminalError(conversation.current_state),
            )

        if conversation.current_state not in _SEARCHABLE_STATES:
            exc = InvalidStateTransitionError(
                from_state=conversation.current_state,
                to_state=ConversationState.TRANSACTION_SEARCH.value,
                reason=(
                    f"Transaction search is not permitted in state '{conversation.current_state}'."
                ),
            )
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"state={conversation.current_state}",
                output_summary=exc.message,
                exc=exc,
            )

        try:
            assess_search_signal_sufficiency(criteria)
        except TransactionSearchValidationError as exc:
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=(
                    f"has_merchant={criteria.merchant is not None}, "
                    f"has_amount={criteria.amount is not None}, "
                    f"has_date={criteria.transaction_date is not None}, "
                    f"has_desc={criteria.description is not None}, "
                    f"has_method={criteria.payment_method is not None}"
                ),
                output_summary=exc.message,
                exc=exc,
            )

        search_reference = _generate_search_reference()
        try:
            ConversationStateMachine.transition(
                db,
                conversation,
                ConversationState.TRANSACTION_SEARCH,
                reason=f"Initiated transaction search batch {search_reference}",
            )
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.TRANSACTION_SEARCH_STARTED,
                event_status=EventStatus.SUCCESS,
                input_summary=(
                    f"search_ref={search_reference}, "
                    f"has_merchant={criteria.merchant is not None}, "
                    f"has_amount={criteria.amount is not None}, "
                    f"has_date={criteria.transaction_date is not None}, "
                    f"method={criteria.payment_method or 'ANY'}"
                ),
                output_summary="Account-scoped transaction lookup started",
            )

            # Supersede any unchosen candidates from earlier search batches.
            db.execute(
                update(TransactionCandidate)
                .where(
                    TransactionCandidate.conversation_id == conversation.id,
                    TransactionCandidate.status == "CANDIDATE",
                )
                .values(status="NOT_SELECTED")
            )

            scoped_rows = cls._fetch_scoped_transactions(
                db,
                account_id=conversation.account_id,
                criteria=criteria,
            )

            scored: list[ScoredCandidate] = []
            for tx in scoped_rows:
                result = score_transaction(
                    criteria,
                    tx,
                    date_tolerance_days=resolved_settings.transaction_date_tolerance_days,
                )
                if (
                    result is not None
                    and result.match_score >= resolved_settings.transaction_min_match_score
                ):
                    scored.append(result)

            # Deterministic ranking and tie-breaking:
            # 1) match_score descending, 2) transaction_date descending, 3) transaction.id ascending.
            scored.sort(
                key=lambda item: (
                    -item.match_score,
                    -item.transaction.transaction_date.timestamp(),
                    item.transaction.id,
                )
            )
            top_matches = scored[: resolved_settings.transaction_max_candidates]

            persisted_candidates: list[TransactionCandidate] = []
            for item in top_matches:
                candidate = TransactionCandidate(
                    conversation_id=conversation.id,
                    transaction_id=item.transaction.id,
                    search_reference=search_reference,
                    match_score=item.match_score,
                    match_reasons=item.match_reasons,
                    status="CANDIDATE",
                )
                candidate.transaction = item.transaction
                db.add(candidate)
                persisted_candidates.append(candidate)

            db.flush()
            duration_ms = int((time.perf_counter() - started) * 1000)

            if persisted_candidates:
                ConversationStateMachine.transition(
                    db,
                    conversation,
                    ConversationState.TRANSACTION_SELECTION,
                    reason=(
                        f"Found {len(persisted_candidates)} candidate(s) in batch {search_reference}"
                    ),
                )
                EventService.record_event(
                    db,
                    conversation_id=conversation.id,
                    event_type=EventType.TRANSACTION_SEARCH_COMPLETED,
                    event_status=EventStatus.SUCCESS,
                    input_summary=f"search_ref={search_reference}",
                    output_summary=(
                        f"candidates={len(persisted_candidates)}, "
                        f"state={conversation.current_state}"
                    ),
                    duration_ms=duration_ms,
                )
            else:
                ConversationStateMachine.transition(
                    db,
                    conversation,
                    ConversationState.ISSUE_COLLECTION,
                    reason=(
                        f"No candidates met threshold for batch {search_reference}; "
                        "awaiting refined search"
                    ),
                )
                EventService.record_event(
                    db,
                    conversation_id=conversation.id,
                    event_type=EventType.TRANSACTION_SEARCH_EMPTY,
                    event_status=EventStatus.SUCCESS,
                    input_summary=f"search_ref={search_reference}",
                    output_summary=(
                        f"candidates=0, state={conversation.current_state}"
                    ),
                    duration_ms=duration_ms,
                )

            if commit:
                db.commit()
                for candidate in persisted_candidates:
                    db.refresh(candidate)
            return search_reference, persisted_candidates
        except DisputeLineError:
            if commit:
                db.rollback()
            raise
        except SQLAlchemyError as exc:
            if commit:
                db.rollback()
            raise DisputeLineError(
                code="TRANSACTION_SEARCH_FAILED",
                message="Unable to complete transaction search due to a storage error.",
                status_code=500,
            ) from exc

    @classmethod
    def select_candidate(
        cls,
        db: Session,
        conversation: Conversation,
        *,
        search_reference: str,
        candidate_id: int,
    ) -> TransactionCandidate:
        """Validate candidate ownership, batch freshness, and state; atomically select candidate."""
        started = time.perf_counter()

        if conversation.current_state in _TERMINAL_STATE_VALUES:
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"search_ref={search_reference}, candidate_id={candidate_id}",
                output_summary=f"Rejected selection in terminal state '{conversation.current_state}'",
                exc=ConversationTerminalError(conversation.current_state),
            )

        if conversation.current_state != ConversationState.TRANSACTION_SELECTION.value:
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"state={conversation.current_state}, candidate_id={candidate_id}",
                output_summary=(
                    f"Transaction selection requires state 'TRANSACTION_SELECTION', "
                    f"not '{conversation.current_state}'"
                ),
                exc=CandidateSelectionError(
                    f"Transaction selection is not permitted in state '{conversation.current_state}'.",
                    error_code="INVALID_STATE_FOR_SELECTION",
                    status_code=409,
                ),
            )

        latest_batch = db.scalar(
            select(TransactionCandidate.search_reference)
            .where(TransactionCandidate.conversation_id == conversation.id)
            .order_by(TransactionCandidate.created_at.desc(), TransactionCandidate.id.desc())
            .limit(1)
        )

        candidate = db.scalar(
            select(TransactionCandidate)
            .options(joinedload(TransactionCandidate.transaction))
            .where(
                TransactionCandidate.id == candidate_id,
                TransactionCandidate.conversation_id == conversation.id,
            )
        )

        if candidate is None:
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"search_ref={search_reference}, candidate_id={candidate_id}",
                output_summary="Rejected unknown or cross-conversation candidate ID",
                exc=CandidateSelectionError(
                    "Selected candidate was not found for this conversation.",
                    error_code="CANDIDATE_NOT_FOUND",
                    status_code=404,
                ),
            )

        if candidate.search_reference != search_reference or latest_batch != search_reference:
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"search_ref={search_reference}, candidate_id={candidate_id}",
                output_summary="Rejected candidate from stale or mismatched search batch",
                exc=CandidateSelectionError(
                    "Selected candidate does not belong to the active search batch.",
                    error_code="STALE_SEARCH_BATCH",
                    status_code=409,
                ),
            )

        if candidate.status != "CANDIDATE":
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"search_ref={search_reference}, candidate_id={candidate_id}",
                output_summary=f"Rejected non-selectable candidate with status '{candidate.status}'",
                exc=CandidateSelectionError(
                    f"Candidate is no longer selectable (status: {candidate.status}).",
                    error_code="CANDIDATE_NOT_SELECTABLE",
                    status_code=409,
                ),
            )

        if candidate.transaction is None or candidate.transaction.account_id != conversation.account_id:
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"search_ref={search_reference}, candidate_id={candidate_id}",
                output_summary="Rejected candidate linked to unauthorized account",
                exc=CandidateSelectionError(
                    "Selected transaction is outside the authorized account scope.",
                    error_code="ACCOUNT_SCOPE_VIOLATION",
                    status_code=403,
                ),
            )

        try:
            selected_time = utc_now()
            candidate.status = "SELECTED"
            candidate.selected_at = selected_time

            db.execute(
                update(TransactionCandidate)
                .where(
                    TransactionCandidate.conversation_id == conversation.id,
                    TransactionCandidate.search_reference == search_reference,
                    TransactionCandidate.id != candidate.id,
                )
                .values(status="NOT_SELECTED")
            )

            ConversationStateMachine.transition(
                db,
                conversation,
                ConversationState.EXPLANATION_COLLECTION,
                reason=f"Customer selected candidate {candidate.id} ({candidate.transaction.transaction_reference})",
            )

            MessageService.add_assistant_message(
                db,
                conversation,
                content=(
                    f"You selected the {candidate.transaction.merchant} transaction "
                    f"({candidate.transaction.currency} {candidate.transaction.amount:.2f}, "
                    f"ref {candidate.transaction.transaction_reference}). "
                    "Could you please explain what went wrong with this payment so I can prepare your dispute draft?"
                ),
                commit=False,
            )

            db.flush()
            duration_ms = int((time.perf_counter() - started) * 1000)
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.TRANSACTION_SELECTED,
                event_status=EventStatus.SUCCESS,
                input_summary=f"search_ref={search_reference}, candidate_id={candidate.id}",
                output_summary=(
                    f"tx_ref={candidate.transaction.transaction_reference}, "
                    f"state={conversation.current_state}"
                ),
                duration_ms=duration_ms,
            )
            db.commit()
            db.refresh(candidate)
            return candidate
        except DisputeLineError:
            db.rollback()
            raise
        except SQLAlchemyError as exc:
            db.rollback()
            raise DisputeLineError(
                code="CANDIDATE_SELECTION_FAILED",
                message="Unable to record transaction selection due to a storage error.",
                status_code=500,
            ) from exc
