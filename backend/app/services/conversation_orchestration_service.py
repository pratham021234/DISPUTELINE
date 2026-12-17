from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, NoReturn

from pydantic import ValidationError
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.base import utc_now
from app.models.conversation import Conversation
from app.models.conversation_context import ConversationContext
from app.models.message import Message
from app.models.message_process_record import MessageProcessRecord
from app.models.transaction_candidate import TransactionCandidate
from app.schemas.conversation import MessageResponse
from app.schemas.draft import DisputeDraftResponse
from app.schemas.orchestration import (
    InterpretationSummary,
    ProcessMessageResponse,
    ProcessResponseType,
)
from app.schemas.transaction_search import (
    TransactionCandidateResponse,
    TransactionSearchRequest,
)
from app.schemas.understanding import (
    ConversationInterpretation,
    ExplanationInterpretation,
    IssueCategory,
)
from app.services.conversation_state_machine import (
    TERMINAL_STATES,
    ConversationState,
    ConversationStateMachine,
)
from app.services.conversation_understanding_service import ConversationUnderstandingService
from app.services.dispute_draft_service import (
    DisputeDraftService,
    build_transaction_snapshot,
)
from app.services.event_service import EventService, EventStatus, EventType
from app.services.exceptions import (
    ConversationTerminalError,
    DisputeLineError,
    InvalidStateTransitionError,
    MessageNotFoundError,
    MessageProcessingConflictError,
    MessageValidationError,
    ProcessLeaseExpiredError,
    TransactionSearchValidationError,
)
from app.services.gemini_client import GeminiClientProtocol
from app.services.message_service import MessageService
from app.services.sensitive_data import (
    detect_credential_solicitation,
    detect_sensitive_data,
)
from app.services.transaction_search_service import (
    TransactionSearchService,
    assess_search_signal_sufficiency,
)

_TERMINAL_STATE_VALUES: frozenset[str] = frozenset(state.value for state in TERMINAL_STATES)
_ORCHESTRABLE_STATES: frozenset[str] = frozenset(
    {
        ConversationState.ISSUE_COLLECTION.value,
        ConversationState.TRANSACTION_SELECTION.value,
        ConversationState.EXPLANATION_COLLECTION.value,
        ConversationState.DRAFT_REVIEW.value,
        ConversationState.CONFIRMATION.value,
    }
)
_TRANSACTION_FIELDS: tuple[str, ...] = (
    "merchant",
    "amount",
    "currency",
    "transaction_date",
    "payment_method",
    "description",
)
_IDENTIFYING_FIELDS: tuple[str, ...] = ("merchant", "amount", "transaction_date", "payment_method")
_CORRECTION_CUE_PATTERN = re.compile(
    r"(?i)(?:"
    r"\b(?:actually|sorry|i\s+meant|meant|correction|corrected|instead|"
    r"wrong\s+(?:amount|merchant|date|payment\s+method|method|one)|"
    r"change\s+(?:it|that|the\s+\w+)\s+to|make\s+(?:it|that)|"
    r"update\s+(?:it|that|the\s+\w+)\s+to|rather)\b|"
    r"\bno\s*,\s*(?:it\s+was|that(?:'s|\s+is)|the\b)|"
    r"\bnot\s+(?:my\s+)?(?:card|upi|that(?:\s+one)?)\b|"
    r"\bnot\s+(?:₹|rs\.?\s*|inr\s*)?\d+(?:\.\d+)?\b"
    r")"
)

_FIELD_REJECTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "amount": re.compile(
        r"(?i)\b(?:(?:that|the)\s+amount\s+(?:is\s+)?(?:incorrect|wrong|not\s+right)|"
        r"(?:wrong|incorrect)\s+amount|not\s+that\s+amount)\b"
    ),
    "merchant": re.compile(
        r"(?i)\b(?:(?:that|the)\s+(?:merchant|store|vendor)(?:\s+name)?\s+(?:is\s+)?(?:incorrect|wrong|not\s+right)|"
        r"(?:wrong|incorrect)\s+(?:merchant|store|vendor)(?:\s+name)?|not\s+that\s+(?:merchant|store|vendor))\b"
    ),
    "transaction_date": re.compile(
        r"(?i)\b(?:(?:that|the)\s+(?:transaction\s+)?date\s+(?:is\s+)?(?:incorrect|wrong|not\s+right)|"
        r"(?:wrong|incorrect)\s+(?:transaction\s+)?date|not\s+that\s+date)\b"
    ),
    "payment_method": re.compile(
        r"(?i)\b(?:(?:that|the)\s+(?:payment\s+)?method\s+(?:is\s+)?(?:incorrect|wrong|not\s+right)|"
        r"(?:wrong|incorrect)\s+(?:payment\s+)?method|not\s+that\s+(?:payment\s+)?method)\b"
    ),
}


def _has_correction_cue(message_text: str) -> bool:
    return bool(_CORRECTION_CUE_PATTERN.search(message_text))


def _extract_rejected_fields(message_text: str) -> set[str]:
    return {
        field_name
        for field_name, pattern in _FIELD_REJECTION_PATTERNS.items()
        if pattern.search(message_text)
    }


def _values_equal(field_name: str, existing: object, incoming: object) -> bool:
    if existing is None or incoming is None:
        return existing is incoming
    if field_name in {"merchant", "currency", "payment_method", "description"}:
        return " ".join(str(existing).lower().split()) == " ".join(str(incoming).lower().split())
    return existing == incoming


def _serialize_field_value(value: object) -> str:
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _compute_search_signature(req: TransactionSearchRequest) -> str:
    canonical = {
        "merchant": req.merchant.lower() if req.merchant else None,
        "amount": f"{req.amount:.2f}" if req.amount is not None else None,
        "transaction_date": req.transaction_date.isoformat() if req.transaction_date else None,
        "payment_method": req.payment_method,
        "description": req.description.lower() if req.description else None,
    }
    raw = json.dumps(canonical, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _build_conflict_question(
    conflict_fields: list[str],
    provenance: dict[str, Any],
) -> str:
    field = conflict_fields[0]
    info = provenance.get(field, {})
    candidates = info.get("candidate_values", [])
    label = field.replace("_", " ")
    if len(candidates) >= 2:
        return (
            f"You mentioned two different values for the {label} "
            f"({candidates[0]} and {candidates[1]}). Could you clarify which {label} applies?"
        )
    return f"Could you clarify the {label} for the transaction you want to dispute?"


def _build_missing_question(
    missing_fields: list[str],
    *,
    is_repeat_clarification: bool,
    interpretation: ConversationInterpretation,
    context: ConversationContext,
    last_assistant_content: str | None = None,
) -> str:
    # Use Gemini's suggested question only if it is safe, non-redundant against known context,
    # non-duplicate compared to the previous assistant message, and not repeating a loop.
    if (
        not is_repeat_clarification
        and interpretation.suggested_question
        and not detect_sensitive_data(interpretation.suggested_question).found
        and not detect_credential_solicitation(interpretation.suggested_question)
    ):
        # Verify Gemini isn't asking for a primary field we already have resolved in context.
        known_primary = {
            f
            for f in _IDENTIFYING_FIELDS
            if getattr(context, f) is not None
        }
        gemini_missing = set(interpretation.missing_fields)
        if not (gemini_missing & known_primary) and (
            last_assistant_content is None
            or interpretation.suggested_question.strip() != last_assistant_content.strip()
        ):
            return interpretation.suggested_question

    # Backend deterministic fallback / repeat-aware clarification phrasing.
    needed = [f for f in ("merchant", "amount", "transaction_date", "payment_method") if f in missing_fields]
    if not needed:
        needed = ["merchant", "amount"]

    readable = [f.replace("_", " ") for f in needed[:2]]
    if is_repeat_clarification:
        candidate = (
            f"To narrow down your transaction, could you share any additional detail such as the "
            f"{' or '.join(readable)}?"
        )
    elif len(readable) == 1:
        candidate = f"Could you share the {readable[0]} for the transaction you are reporting?"
    else:
        candidate = f"Could you share the {readable[0]} and approximate {readable[1]} for the transaction?"

    if last_assistant_content is not None and candidate.strip() == last_assistant_content.strip():
        return (
            "Please share any new detail you remember—such as the merchant name, exact or approximate "
            "amount, date, or payment method (UPI or card)—so I can look up the transaction."
        )
    return candidate


class ConversationOrchestrationService:
    """Backend-controlled multi-turn orchestration tying understanding, context, and search."""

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
    def _validate_preconditions(
        cls,
        db: Session,
        conversation: Conversation,
        message_id: int,
    ) -> Message:
        if conversation.current_state in _TERMINAL_STATE_VALUES:
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"message_id={message_id}",
                output_summary=f"Rejected orchestration in terminal state '{conversation.current_state}'",
                exc=ConversationTerminalError(conversation.current_state),
            )

        if conversation.current_state not in _ORCHESTRABLE_STATES:
            exc = InvalidStateTransitionError(
                from_state=conversation.current_state,
                to_state=conversation.current_state,
                reason=f"Cannot orchestrate messages in state '{conversation.current_state}'.",
            )
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"message_id={message_id}, state={conversation.current_state}",
                output_summary=exc.message,
                exc=exc,
            )

        message = db.scalar(
            select(Message).where(
                Message.id == message_id,
                Message.conversation_id == conversation.id,
            )
        )
        if message is None:
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"message_id={message_id}",
                output_summary="Rejected unknown or cross-conversation message_id",
                exc=MessageNotFoundError(),
            )

        if message.role != "customer":
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"message_id={message.id}, role={message.role}",
                output_summary="Rejected orchestration of non-customer message",
                exc=MessageValidationError(
                    "Only customer messages can be processed.",
                    error_code="INVALID_MESSAGE_ROLE_FOR_INTERPRETATION",
                ),
            )

        sensitive_match = detect_sensitive_data(message.content)
        if sensitive_match.found:
            cats = ",".join(sensitive_match.categories)
            cls._record_validation_failure_and_raise(
                db,
                conversation_id=conversation.id,
                input_summary=f"message_id={message.id}",
                output_summary=f"Rejected sensitive message before orchestration ({cats})",
                exc=MessageValidationError(
                    "Message contains sensitive credentials and cannot be processed.",
                    error_code="SENSITIVE_DATA_REJECTED",
                ),
            )
        return message

    @staticmethod
    def _claim_or_replay_process_record(
        db: Session,
        conversation: Conversation,
        message_id: int,
        *,
        lease_seconds: float,
    ) -> tuple[int | None, str | None, ProcessMessageResponse | None]:
        """Claim bounded fenced processing lease in DB or return stored idempotent response."""
        now = utc_now()
        lease_token = f"lease_{secrets.token_hex(16)}"
        lease_expires_at = now + timedelta(seconds=lease_seconds)

        existing = db.scalar(
            select(MessageProcessRecord).where(MessageProcessRecord.message_id == message_id)
        )
        if existing is not None:
            if existing.status == "COMPLETED" and existing.response_payload is not None:
                return None, None, ProcessMessageResponse.model_validate(existing.response_payload)

            if existing.status == "FAILED":
                res = db.execute(
                    update(MessageProcessRecord)
                    .where(
                        MessageProcessRecord.id == existing.id,
                        MessageProcessRecord.status == "FAILED",
                    )
                    .values(
                        status="PROCESSING",
                        lease_token=lease_token,
                        processing_started_at=now,
                        lease_expires_at=lease_expires_at,
                        attempt_count=MessageProcessRecord.attempt_count + 1,
                        error_code=None,
                        completed_at=None,
                    )
                )
                if res.rowcount == 0:
                    db.rollback()
                    raced = db.scalar(
                        select(MessageProcessRecord).where(
                            MessageProcessRecord.message_id == message_id
                        )
                    )
                    if raced is not None and raced.status == "COMPLETED" and raced.response_payload is not None:
                        return None, None, ProcessMessageResponse.model_validate(raced.response_payload)
                    raise MessageProcessingConflictError()

                db.refresh(existing)
                EventService.record_event(
                    db,
                    conversation_id=conversation.id,
                    event_type=EventType.ORCHESTRATION_STARTED,
                    event_status=EventStatus.SUCCESS,
                    input_summary=(
                        f"message_id={message_id}, retry=true, attempt={existing.attempt_count}"
                    ),
                    output_summary=f"state={conversation.current_state}",
                )
                db.commit()
                return existing.id, lease_token, None

            if existing.status == "PROCESSING":
                if existing.lease_expires_at is not None and existing.lease_expires_at > now:
                    raise MessageProcessingConflictError()

                # Existing lease is expired (or legacy missing lease_expires_at): attempt atomic CAS takeover.
                lease_match = (
                    MessageProcessRecord.lease_token.is_(None)
                    if existing.lease_token is None
                    else MessageProcessRecord.lease_token == existing.lease_token
                )
                expiry_match = or_(
                    MessageProcessRecord.lease_expires_at.is_(None),
                    MessageProcessRecord.lease_expires_at <= now,
                )
                res = db.execute(
                    update(MessageProcessRecord)
                    .where(
                        MessageProcessRecord.id == existing.id,
                        MessageProcessRecord.status == "PROCESSING",
                        lease_match,
                        expiry_match,
                    )
                    .values(
                        status="PROCESSING",
                        lease_token=lease_token,
                        processing_started_at=now,
                        lease_expires_at=lease_expires_at,
                        attempt_count=MessageProcessRecord.attempt_count + 1,
                        error_code=None,
                        completed_at=None,
                    )
                )
                if res.rowcount == 0:
                    db.rollback()
                    raced = db.scalar(
                        select(MessageProcessRecord).where(
                            MessageProcessRecord.message_id == message_id
                        )
                    )
                    if raced is not None and raced.status == "COMPLETED" and raced.response_payload is not None:
                        return None, None, ProcessMessageResponse.model_validate(raced.response_payload)
                    raise MessageProcessingConflictError()

                db.refresh(existing)
                EventService.record_event(
                    db,
                    conversation_id=conversation.id,
                    event_type=EventType.ORCHESTRATION_LEASE_RECOVERED,
                    event_status=EventStatus.SUCCESS,
                    input_summary=f"message_id={message_id}, attempt={existing.attempt_count}",
                    output_summary="Recovered expired processing lease via atomic compare-and-set",
                )
                db.commit()
                return existing.id, lease_token, None

        record = MessageProcessRecord(
            conversation_id=conversation.id,
            message_id=message_id,
            status="PROCESSING",
            lease_token=lease_token,
            processing_started_at=now,
            lease_expires_at=lease_expires_at,
            attempt_count=1,
        )
        try:
            db.add(record)
            db.flush()
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.ORCHESTRATION_STARTED,
                event_status=EventStatus.SUCCESS,
                input_summary=f"message_id={message_id}, retry=false, attempt=1",
                output_summary=f"state={conversation.current_state}",
            )
            db.commit()
            return record.id, lease_token, None
        except IntegrityError:
            db.rollback()
            raced = db.scalar(
                select(MessageProcessRecord).where(MessageProcessRecord.message_id == message_id)
            )
            if raced is not None and raced.status == "COMPLETED" and raced.response_payload is not None:
                return None, None, ProcessMessageResponse.model_validate(raced.response_payload)
            raise MessageProcessingConflictError()

    @staticmethod
    def _merge_context(
        db: Session,
        conversation: Conversation,
        message: Message,
        interpretation: ConversationInterpretation,
    ) -> tuple[ConversationContext, list[str]]:
        """Deterministically merge newly extracted fields into persisted ConversationContext."""
        context = db.scalar(
            select(ConversationContext).where(
                ConversationContext.conversation_id == conversation.id
            )
        )
        is_new = context is None
        if context is None:
            context = ConversationContext(
                conversation_id=conversation.id,
                fields_requiring_clarification=[],
                field_provenance={},
                context_version=1,
            )
            db.add(context)
            db.flush()

        provenance: dict[str, Any] = dict(context.field_provenance or {})
        active_conflicts: set[str] = {
            fname
            for fname, meta in provenance.items()
            if isinstance(meta, dict) and meta.get("status") == "CONFLICT"
        }

        correction_cue = _has_correction_cue(message.content)
        rejected_fields = _extract_rejected_fields(message.content)
        cleared_fields: set[str] = set()
        now_iso = utc_now().isoformat()

        # 1. Merge issue_category separately from transaction criteria.
        new_cat = interpretation.issue_category
        if new_cat != IssueCategory.UNKNOWN:
            if context.issue_category in (None, IssueCategory.UNKNOWN.value):
                context.issue_category = new_cat.value
                provenance["issue_category"] = {
                    "message_id": message.id,
                    "status": "EXTRACTED",
                    "updated_at": now_iso,
                }
            elif context.issue_category != new_cat.value and correction_cue:
                prev_cat = context.issue_category
                context.issue_category = new_cat.value
                provenance["issue_category"] = {
                    "message_id": message.id,
                    "status": "CORRECTED",
                    "previous_value": prev_cat,
                    "updated_at": now_iso,
                }

        # 2. Merge extracted transaction fields deterministically.
        extracted = interpretation.extracted_transaction
        for field_name in _TRANSACTION_FIELDS:
            incoming = getattr(extracted, field_name)
            existing = getattr(context, field_name)
            if incoming is None:
                # Never overwrite previously extracted values with null unless the customer
                # explicitly rejected this specific field (e.g., "No, that amount is incorrect").
                if field_name in rejected_fields and (
                    existing is not None or field_name in active_conflicts
                ):
                    prev_serialized = _serialize_field_value(existing) if existing is not None else None
                    setattr(context, field_name, None)
                    active_conflicts.discard(field_name)
                    cleared_fields.add(field_name)
                    provenance[field_name] = {
                        "message_id": message.id,
                        "status": "CLEARED_BY_CUSTOMER",
                        "previous_value": prev_serialized,
                        "updated_at": now_iso,
                    }
                continue
            if field_name in active_conflicts:
                conflict_meta = provenance.get(field_name, {})
                candidate_strs = [str(v) for v in conflict_meta.get("candidate_values", [])]
                incoming_str = _serialize_field_value(incoming)
                matches_candidate = any(
                    _values_equal(field_name, cand, incoming_str) for cand in candidate_strs
                )
                if matches_candidate or correction_cue:
                    setattr(context, field_name, incoming)
                    active_conflicts.discard(field_name)
                    provenance[field_name] = {
                        "message_id": message.id,
                        "status": "RESOLVED",
                        "updated_at": now_iso,
                    }
                continue

            if existing is None:
                setattr(context, field_name, incoming)
                provenance[field_name] = {
                    "message_id": message.id,
                    "status": "EXTRACTED",
                    "updated_at": now_iso,
                }
            elif _values_equal(field_name, existing, incoming):
                # Consistent re-mention does not create conflict or lose original source.
                continue
            elif field_name == "description":
                # Description is supporting context; combine concisely if distinct.
                combined = f"{existing}; {incoming}"
                if len(combined) <= 200:
                    setattr(context, "description", combined)
                provenance["description"] = {
                    "message_id": message.id,
                    "status": "UPDATED",
                    "updated_at": now_iso,
                }
            elif correction_cue:
                setattr(context, field_name, incoming)
                provenance[field_name] = {
                    "message_id": message.id,
                    "status": "CORRECTED",
                    "previous_value": _serialize_field_value(existing),
                    "updated_at": now_iso,
                }
            else:
                # Unresolved conflict without explicit correction: clear active value and flag clarification.
                setattr(context, field_name, None)
                active_conflicts.add(field_name)
                provenance[field_name] = {
                    "message_id": message.id,
                    "status": "CONFLICT",
                    "candidate_values": [
                        _serialize_field_value(existing),
                        _serialize_field_value(incoming),
                    ],
                    "updated_at": now_iso,
                }

        # 3. Compute fields still requiring clarification.
        conflict_list = sorted(active_conflicts)
        filtered_missing = [
            f
            for f in interpretation.missing_fields
            if (
                f in active_conflicts
                or (
                    f == "issue_details"
                    and context.issue_category in (None, IssueCategory.UNKNOWN.value)
                )
                or (f != "issue_details" and getattr(context, f, None) is None)
            )
        ]
        for cf in sorted(set(conflict_list) | cleared_fields):
            if cf not in filtered_missing:
                filtered_missing.append(cf)

        context.fields_requiring_clarification = filtered_missing
        context.field_provenance = provenance
        context.latest_customer_message_id = message.id
        if not is_new:
            context.context_version += 1
        context.updated_at = utc_now()
        db.flush()

        EventService.record_event(
            db,
            conversation_id=conversation.id,
            event_type=EventType.CONTEXT_UPDATED,
            event_status=EventStatus.SUCCESS,
            input_summary=f"message_id={message.id}",
            output_summary=(
                f"context_version={context.context_version}, "
                f"conflicts={len(conflict_list)}, "
                f"has_merchant={context.merchant is not None}, "
                f"has_amount={context.amount is not None}, "
                f"has_date={context.transaction_date is not None}"
            ),
        )
        return context, conflict_list

    @classmethod
    def _mark_process_failed(
        cls,
        db: Session,
        *,
        conversation_id: int,
        record_id: int,
        lease_token: str,
        error_code: str,
        error_message: str,
        duration_ms: int,
    ) -> None:
        db.rollback()
        now = utc_now()
        cas = db.execute(
            update(MessageProcessRecord)
            .where(
                MessageProcessRecord.id == record_id,
                MessageProcessRecord.status == "PROCESSING",
                MessageProcessRecord.lease_token == lease_token,
                MessageProcessRecord.lease_expires_at > now,
            )
            .values(
                status="FAILED",
                error_code=error_code,
                completed_at=now,
            )
        )
        if cas.rowcount == 0:
            db.rollback()
            EventService.record_event(
                db,
                conversation_id=conversation_id,
                event_type=EventType.ORCHESTRATION_LEASE_EXPIRED,
                event_status=EventStatus.FAILED,
                output_summary="Ignored failure update from expired or superseded processing lease",
                error_code="ORCHESTRATION_LEASE_EXPIRED",
                duration_ms=duration_ms,
            )
            db.commit()
            return

        EventService.record_event(
            db,
            conversation_id=conversation_id,
            event_type=EventType.ORCHESTRATION_FAILED,
            event_status=EventStatus.FAILED,
            output_summary=error_message,
            error_code=error_code,
            duration_ms=duration_ms,
        )
        db.commit()

    @classmethod
    def process_customer_message(
        cls,
        db: Session,
        conversation: Conversation,
        *,
        message_id: int,
        gemini_client: GeminiClientProtocol,
        app_settings: Settings | None = None,
    ) -> ProcessMessageResponse:
        """Orchestrate interpretation, context merge, clarification, or transaction search."""
        started = time.perf_counter()
        resolved_settings = app_settings or get_settings()

        message = cls._validate_preconditions(db, conversation, message_id)
        is_explanation_phase = conversation.current_state in {
            ConversationState.EXPLANATION_COLLECTION.value,
            ConversationState.DRAFT_REVIEW.value,
            ConversationState.CONFIRMATION.value,
        }

        selected_tx_snapshot: dict[str, Any] | None = None
        collected_explanation_fields: dict[str, Any] = {}
        active_draft_version: int | None = None
        if is_explanation_phase:
            # Verify immutable selected transaction BEFORE claiming lease or calling Gemini.
            verified_tx = DisputeDraftService.get_verified_selected_transaction(db, conversation)
            selected_tx_snapshot = build_transaction_snapshot(verified_tx)
            existing_ctx = db.scalar(
                select(ConversationContext).where(
                    ConversationContext.conversation_id == conversation.id
                )
            )
            if existing_ctx is not None:
                collected_explanation_fields = dict(existing_ctx.explanation_state or {})
                collected_explanation_fields["issue_category"] = existing_ctx.issue_category
            existing_draft = DisputeDraftService.get_active_draft(db, conversation.id)
            if existing_draft is not None:
                active_draft_version = existing_draft.draft_version

        record_id, claimed_lease_token, cached_response = cls._claim_or_replay_process_record(
            db,
            conversation,
            message.id,
            lease_seconds=resolved_settings.orchestration_lease_seconds,
        )
        if cached_response is not None:
            return cached_response
        assert record_id is not None and claimed_lease_token is not None

        # Run Gemini understanding OUTSIDE any long-lived SQLite write transaction.
        search_interpretation: ConversationInterpretation | None = None
        explanation_interpretation: ExplanationInterpretation | None = None
        try:
            if is_explanation_phase:
                explanation_interpretation, _model_name = (
                    ConversationUnderstandingService.interpret_explanation(
                        db,
                        conversation,
                        message_id=message.id,
                        gemini_client=gemini_client,
                        selected_transaction_summary=selected_tx_snapshot,
                        collected_explanation_fields=collected_explanation_fields,
                        active_draft_version=active_draft_version,
                        app_settings=resolved_settings,
                    )
                )
            else:
                search_interpretation, _model_name = (
                    ConversationUnderstandingService.interpret_message(
                        db,
                        conversation,
                        message_id=message.id,
                        gemini_client=gemini_client,
                        app_settings=resolved_settings,
                    )
                )
        except DisputeLineError as exc:
            duration_ms = int((time.perf_counter() - started) * 1000)
            cls._mark_process_failed(
                db,
                conversation_id=conversation.id,
                record_id=record_id,
                lease_token=claimed_lease_token,
                error_code=exc.code,
                error_message=exc.message,
                duration_ms=duration_ms,
            )
            raise

        state_before = conversation.current_state
        try:
            # Expire stale pre-Gemini ORM cache (expire_on_commit=False) before post-Gemini writes
            # so concurrent commits (such as PATCH /draft) are read freshly from SQLite.
            db.expire_all()
            db.refresh(conversation)
            db.refresh(message)
            last_assistant_content = db.scalar(
                select(Message.content)
                .where(
                    Message.conversation_id == conversation.id,
                    Message.role == "assistant",
                )
                .order_by(Message.created_at.desc(), Message.id.desc())
                .limit(1)
            )
            assistant_msg: Message | None = None
            search_reference: str | None = None
            candidate_responses: list[TransactionCandidateResponse] = []
            dispute_draft_response: DisputeDraftResponse | None = None
            response_type: ProcessResponseType
            missing_for_response: list[str] = []
            requires_action = True

            if is_explanation_phase:
                assert explanation_interpretation is not None
                selected_tx = DisputeDraftService.get_verified_selected_transaction(
                    db, conversation
                )
                active_draft_before = DisputeDraftService.get_active_draft(db, conversation.id)

                has_substantive_revision = (
                    explanation_interpretation.is_correction
                    or bool(explanation_interpretation.rejected_fields)
                    or any(
                        getattr(explanation_interpretation, fname) is not None
                        for fname in (
                            "expected_outcome",
                            "actual_outcome",
                            "timeline_details",
                            "merchant_contacted",
                            "merchant_contact_details",
                            "refund_reversal_details",
                            "requested_resolution",
                        )
                    )
                )

                # Natural-language confirmation ("yes", "I want to proceed") NEVER creates a case,
                # NEVER generates a confirmation token, and NEVER mutates draft state.
                if (
                    conversation.current_state
                    in {
                        ConversationState.DRAFT_REVIEW.value,
                        ConversationState.CONFIRMATION.value,
                    }
                    and not has_substantive_revision
                ):
                    context = db.scalar(
                        select(ConversationContext).where(
                            ConversationContext.conversation_id == conversation.id
                        )
                    )
                    ver_num = (
                        active_draft_before.draft_version
                        if active_draft_before is not None
                        else 1
                    )
                    in_confirm_state = (
                        conversation.current_state == ConversationState.CONFIRMATION.value
                    )
                    guidance = (
                        f"Your confirmation review is still pending for draft Version {ver_num}. "
                        "A chat message alone cannot submit a dispute case—please confirm explicitly "
                        "using the confirmation action, or cancel confirmation to edit your draft."
                        if in_confirm_state
                        else (
                            f"Your dispute draft (Version {ver_num}) is ready for review. "
                            "When you are ready to submit, please initiate explicit confirmation rather than using a chat reply."
                        )
                    )
                    assistant_msg = MessageService.add_assistant_message(
                        db,
                        conversation,
                        content=guidance,
                        commit=False,
                    )
                    dispute_draft_response = (
                        DisputeDraftService.to_draft_response(
                            active_draft_before,
                            session_reference=conversation.session_reference,
                            current_state=conversation.current_state,
                            selected_tx=selected_tx,
                        )
                        if active_draft_before is not None
                        else None
                    )
                    response_type = ProcessResponseType.CLARIFICATION_REQUIRED
                    interp_summary = InterpretationSummary(
                        issue_category=(
                            context.issue_category
                            if context is not None
                            else explanation_interpretation.issue_category.value
                        ),
                        issue_summary=explanation_interpretation.structured_summary,
                        extracted_merchant=selected_tx.merchant,
                        extracted_amount=selected_tx.amount,
                        extracted_currency=selected_tx.currency,
                        extracted_transaction_date=selected_tx.transaction_date.date(),
                        extracted_payment_method=selected_tx.payment_method,
                        context_version=context.context_version if context is not None else 1,
                    )
                else:
                    context, state, conflicts, cleared_exp = (
                        DisputeDraftService.merge_explanation_into_context(
                            db,
                            conversation,
                            message,
                            explanation_interpretation,
                        )
                    )
                    is_complete, missing_for_response = (
                        DisputeDraftService.assess_explanation_completeness(
                            context,
                            state,
                            conflicts=conflicts,
                            cleared_this_turn=cleared_exp,
                        )
                    )
                    issue_summary_text = explanation_interpretation.structured_summary

                    if conversation.current_state == ConversationState.EXPLANATION_COLLECTION.value:
                        if is_complete:
                            draft = DisputeDraftService.prepare_or_update_draft(
                                db,
                                conversation,
                                selected_tx=selected_tx,
                                context=context,
                                state=state,
                                is_complete=True,
                                missing_fields=missing_for_response,
                                event_type=EventType.DRAFT_PREPARED,
                            )
                            ConversationStateMachine.transition(
                                db,
                                conversation,
                                ConversationState.DRAFT_REVIEW,
                                reason=f"Prepared structured dispute draft v{draft.draft_version}",
                            )
                            summary_text = DisputeDraftService.format_draft_review_message(
                                draft, selected_tx, is_revision=False
                            )
                            assistant_msg = MessageService.add_assistant_message(
                                db,
                                conversation,
                                content=summary_text,
                                commit=False,
                            )
                            dispute_draft_response = DisputeDraftService.to_draft_response(
                                draft,
                                session_reference=conversation.session_reference,
                                current_state=conversation.current_state,
                                selected_tx=selected_tx,
                            )
                            response_type = ProcessResponseType.DRAFT_PREPARED
                        else:
                            question = DisputeDraftService.build_clarification_question(
                                missing_fields=missing_for_response,
                                conflicts=conflicts,
                                state=state,
                                interpretation=explanation_interpretation,
                                last_assistant_content=last_assistant_content,
                            )
                            if missing_for_response:
                                asked = list(state.get("asked_clarification_keys", []))
                                if missing_for_response[0] not in asked:
                                    asked.append(missing_for_response[0])
                                state["asked_clarification_keys"] = asked
                                context.explanation_state = dict(state)
                            assistant_msg = MessageService.add_assistant_message(
                                db,
                                conversation,
                                content=question,
                                commit=False,
                            )
                            EventService.record_event(
                                db,
                                conversation_id=conversation.id,
                                event_type=EventType.CLARIFICATION_REQUESTED,
                                event_status=EventStatus.SUCCESS,
                                input_summary=f"context_version={context.context_version}",
                                output_summary=f"missing={','.join(missing_for_response)}",
                            )
                            response_type = ProcessResponseType.CLARIFICATION_REQUIRED
                    else:
                        # DRAFT_REVIEW or CONFIRMATION substantive conversational revision
                        draft = DisputeDraftService.prepare_or_update_draft(
                            db,
                            conversation,
                            selected_tx=selected_tx,
                            context=context,
                            state=state,
                            is_complete=is_complete,
                            missing_fields=missing_for_response,
                            event_type=EventType.DRAFT_CORRECTED,
                        )
                        if is_complete:
                            if conversation.current_state == ConversationState.CONFIRMATION.value:
                                ConversationStateMachine.transition(
                                    db,
                                    conversation,
                                    ConversationState.DRAFT_REVIEW,
                                    reason=(
                                        f"Revised draft v{draft.draft_version}; invalidated pending "
                                        "confirmation and returned to draft review"
                                    ),
                                )
                            summary_text = DisputeDraftService.format_draft_review_message(
                                draft, selected_tx, is_revision=True
                            )
                            assistant_msg = MessageService.add_assistant_message(
                                db,
                                conversation,
                                content=summary_text,
                                commit=False,
                            )
                            response_type = ProcessResponseType.DRAFT_UPDATED
                        else:
                            if conversation.current_state == ConversationState.CONFIRMATION.value:
                                ConversationStateMachine.transition(
                                    db,
                                    conversation,
                                    ConversationState.DRAFT_REVIEW,
                                    reason=(
                                        f"Draft v{draft.draft_version} changed; invalidated pending confirmation"
                                    ),
                                )
                            ConversationStateMachine.transition(
                                db,
                                conversation,
                                ConversationState.EXPLANATION_COLLECTION,
                                reason=(
                                    f"Draft v{draft.draft_version} became incomplete after correction; "
                                    "collecting missing details"
                                ),
                            )
                            question = DisputeDraftService.build_clarification_question(
                                missing_fields=missing_for_response,
                                conflicts=conflicts,
                                state=state,
                                interpretation=explanation_interpretation,
                                last_assistant_content=last_assistant_content,
                            )
                            assistant_msg = MessageService.add_assistant_message(
                                db,
                                conversation,
                                content=question,
                                commit=False,
                            )
                            EventService.record_event(
                                db,
                                conversation_id=conversation.id,
                                event_type=EventType.CLARIFICATION_REQUESTED,
                                event_status=EventStatus.SUCCESS,
                                input_summary=f"draft_version={draft.draft_version}",
                                output_summary=f"missing={','.join(missing_for_response)}",
                            )
                            response_type = ProcessResponseType.CLARIFICATION_REQUIRED

                        dispute_draft_response = DisputeDraftService.to_draft_response(
                            draft,
                            session_reference=conversation.session_reference,
                            current_state=conversation.current_state,
                            selected_tx=selected_tx,
                        )

                    interp_summary = InterpretationSummary(
                        issue_category=context.issue_category,
                        issue_summary=issue_summary_text,
                        extracted_merchant=selected_tx.merchant,
                        extracted_amount=selected_tx.amount,
                        extracted_currency=selected_tx.currency,
                        extracted_transaction_date=selected_tx.transaction_date.date(),
                        extracted_payment_method=selected_tx.payment_method,
                        context_version=context.context_version,
                    )
            else:
                assert search_interpretation is not None
                interpretation = search_interpretation
                context, conflict_fields = cls._merge_context(
                    db,
                    conversation,
                    message,
                    interpretation,
                )
                cleared_this_turn = sorted(
                    fname
                    for fname, meta in (context.field_provenance or {}).items()
                    if isinstance(meta, dict)
                    and meta.get("status") == "CLEARED_BY_CUSTOMER"
                    and meta.get("message_id") == message.id
                )
                missing_for_response = list(context.fields_requiring_clarification)

                if conflict_fields:
                    if conversation.current_state == ConversationState.TRANSACTION_SELECTION.value:
                        db.execute(
                            update(TransactionCandidate)
                            .where(
                                TransactionCandidate.conversation_id == conversation.id,
                                TransactionCandidate.status == "CANDIDATE",
                            )
                            .values(status="NOT_SELECTED")
                        )
                        ConversationStateMachine.transition(
                            db,
                            conversation,
                            ConversationState.ISSUE_COLLECTION,
                            reason="Conflicting transaction details require customer clarification",
                        )
                    question = _build_conflict_question(conflict_fields, context.field_provenance)
                    assistant_msg = MessageService.add_assistant_message(
                        db,
                        conversation,
                        content=question,
                        commit=False,
                    )
                    context.last_clarification_key = f"conflict:{','.join(conflict_fields)}"
                    EventService.record_event(
                        db,
                        conversation_id=conversation.id,
                        event_type=EventType.CLARIFICATION_REQUESTED,
                        event_status=EventStatus.SUCCESS,
                        input_summary=f"context_version={context.context_version}",
                        output_summary=f"conflict_fields={','.join(conflict_fields)}",
                    )
                    response_type = ProcessResponseType.CLARIFICATION_REQUIRED
                elif cleared_this_turn:
                    if conversation.current_state == ConversationState.TRANSACTION_SELECTION.value:
                        db.execute(
                            update(TransactionCandidate)
                            .where(
                                TransactionCandidate.conversation_id == conversation.id,
                                TransactionCandidate.status == "CANDIDATE",
                            )
                            .values(status="NOT_SELECTED")
                        )
                        ConversationStateMachine.transition(
                            db,
                            conversation,
                            ConversationState.ISSUE_COLLECTION,
                            reason="Customer invalidated stored transaction detail; awaiting updated value",
                        )
                    clarify_key = ",".join(cleared_this_turn)
                    question = _build_missing_question(
                        cleared_this_turn,
                        is_repeat_clarification=(context.last_clarification_key == clarify_key),
                        interpretation=interpretation,
                        context=context,
                        last_assistant_content=last_assistant_content,
                    )
                    assistant_msg = MessageService.add_assistant_message(
                        db,
                        conversation,
                        content=question,
                        commit=False,
                    )
                    context.last_clarification_key = clarify_key
                    missing_for_response = sorted(set(missing_for_response) | set(cleared_this_turn))
                    EventService.record_event(
                        db,
                        conversation_id=conversation.id,
                        event_type=EventType.CLARIFICATION_REQUESTED,
                        event_status=EventStatus.SUCCESS,
                        input_summary=f"context_version={context.context_version}",
                        output_summary=f"cleared={clarify_key}",
                    )
                    response_type = ProcessResponseType.CLARIFICATION_REQUIRED
                else:
                    search_req: TransactionSearchRequest | None = None
                    try:
                        candidate_req = TransactionSearchRequest(
                            merchant=context.merchant,
                            amount=context.amount,
                            transaction_date=context.transaction_date,
                            payment_method=context.payment_method,
                            description=context.description,
                        )
                        assess_search_signal_sufficiency(candidate_req)
                        search_req = candidate_req
                    except (ValidationError, TransactionSearchValidationError):
                        search_req = None

                    if search_req is None:
                        if conversation.current_state == ConversationState.TRANSACTION_SELECTION.value:
                            db.execute(
                                update(TransactionCandidate)
                                .where(
                                    TransactionCandidate.conversation_id == conversation.id,
                                    TransactionCandidate.status == "CANDIDATE",
                                )
                                .values(status="NOT_SELECTED")
                            )
                            ConversationStateMachine.transition(
                                db,
                                conversation,
                                ConversationState.ISSUE_COLLECTION,
                                reason="Updated search criteria require clarification before selection",
                            )
                        if not missing_for_response:
                            missing_for_response = [
                                f
                                for f in ("merchant", "amount", "transaction_date")
                                if getattr(context, f) is None
                            ]
                        clarify_key = ",".join(sorted(missing_for_response))
                        is_repeat = context.last_clarification_key == clarify_key
                        question = _build_missing_question(
                            missing_for_response,
                            is_repeat_clarification=is_repeat,
                            interpretation=interpretation,
                            context=context,
                            last_assistant_content=last_assistant_content,
                        )
                        assistant_msg = MessageService.add_assistant_message(
                            db,
                            conversation,
                            content=question,
                            commit=False,
                        )
                        context.last_clarification_key = clarify_key
                        EventService.record_event(
                            db,
                            conversation_id=conversation.id,
                            event_type=EventType.CLARIFICATION_REQUESTED,
                            event_status=EventStatus.SUCCESS,
                            input_summary=f"context_version={context.context_version}",
                            output_summary=f"missing={clarify_key}",
                        )
                        response_type = ProcessResponseType.CLARIFICATION_REQUIRED
                    else:
                        search_sig = _compute_search_signature(search_req)
                        if (
                            context.last_search_signature == search_sig
                            and conversation.current_state == ConversationState.ISSUE_COLLECTION.value
                        ):
                            # Avoid endlessly repeating an unchanged 0-match search.
                            repeat_missing = [
                                f
                                for f in ("merchant", "amount", "transaction_date", "payment_method")
                                if getattr(context, f) is None
                            ] or ["merchant", "amount"]
                            question = (
                                "No transactions matched the previous details, and no new search details "
                                "were added. Could you provide or correct the merchant name, approximate "
                                "amount, or date?"
                            )
                            assistant_msg = MessageService.add_assistant_message(
                                db,
                                conversation,
                                content=question,
                                commit=False,
                            )
                            missing_for_response = repeat_missing
                            EventService.record_event(
                                db,
                                conversation_id=conversation.id,
                                event_type=EventType.CLARIFICATION_REQUESTED,
                                event_status=EventStatus.SUCCESS,
                                input_summary=f"context_version={context.context_version}",
                                output_summary="Skipped duplicate unchanged no-match search",
                            )
                            response_type = ProcessResponseType.CLARIFICATION_REQUIRED
                        else:
                            EventService.record_event(
                                db,
                                conversation_id=conversation.id,
                                event_type=EventType.TRANSACTION_SEARCH_TRIGGERED,
                                event_status=EventStatus.SUCCESS,
                                input_summary=f"context_version={context.context_version}",
                                output_summary="Triggered deterministic account-scoped search from context",
                            )
                            search_reference, candidates = TransactionSearchService.search_transactions(
                                db,
                                conversation,
                                search_req,
                                app_settings=resolved_settings,
                                commit=False,
                            )
                            context.last_search_signature = search_sig

                            if candidates:
                                candidate_responses = [
                                    TransactionCandidateResponse(
                                        candidate_id=cand.id,
                                        transaction_reference=cand.transaction.transaction_reference,
                                        merchant=cand.transaction.merchant,
                                        amount=cand.transaction.amount,
                                        currency=cand.transaction.currency,
                                        payment_method=cand.transaction.payment_method,
                                        transaction_date=cand.transaction.transaction_date,
                                        status=cand.transaction.status,
                                        match_score=cand.match_score,
                                        match_reasons=list(cand.match_reasons),
                                    )
                                    for cand in candidates
                                ]
                                assistant_msg = MessageService.add_assistant_message(
                                    db,
                                    conversation,
                                    content=(
                                        f"I found {len(candidate_responses)} matching transaction(s) on your "
                                        "account. Please review the options and select the transaction you "
                                        "want to dispute."
                                    ),
                                    commit=False,
                                )
                                EventService.record_event(
                                    db,
                                    conversation_id=conversation.id,
                                    event_type=EventType.TRANSACTION_CANDIDATES_PRESENTED,
                                    event_status=EventStatus.SUCCESS,
                                    input_summary=f"search_ref={search_reference}",
                                    output_summary=f"candidates={len(candidate_responses)}",
                                )
                                response_type = ProcessResponseType.TRANSACTION_CANDIDATES_FOUND
                                missing_for_response = []
                            else:
                                assistant_msg = MessageService.add_assistant_message(
                                    db,
                                    conversation,
                                    content=(
                                        "I couldn't find a matching transaction with those details. "
                                        "Could you double-check or share another detail such as the "
                                        "merchant name, approximate amount, or date?"
                                    ),
                                    commit=False,
                                )
                                EventService.record_event(
                                    db,
                                    conversation_id=conversation.id,
                                    event_type=EventType.NO_TRANSACTIONS_FOUND,
                                    event_status=EventStatus.SUCCESS,
                                    input_summary=f"search_ref={search_reference}",
                                    output_summary="Preserved context in ISSUE_COLLECTION",
                                )
                                response_type = ProcessResponseType.NO_TRANSACTIONS_FOUND
                                missing_for_response = [
                                    f
                                    for f in ("merchant", "amount", "transaction_date")
                                    if getattr(context, f) is None
                                ] or ["merchant", "amount", "transaction_date"]

                interp_summary = InterpretationSummary(
                    issue_category=context.issue_category,
                    issue_summary=interpretation.issue_summary,
                    extracted_merchant=context.merchant,
                    extracted_amount=context.amount,
                    extracted_currency=context.currency,
                    extracted_transaction_date=context.transaction_date,
                    extracted_payment_method=context.payment_method,
                    context_version=context.context_version,
                )

            db.flush()
            response = ProcessMessageResponse(
                session_reference=conversation.session_reference,
                message_id=message.id,
                current_state=conversation.current_state,
                response_type=response_type,
                assistant_message=(
                    MessageResponse.model_validate(assistant_msg)
                    if assistant_msg is not None
                    else None
                ),
                interpretation_summary=interp_summary,
                missing_fields=missing_for_response,
                search_reference=search_reference,
                transaction_candidates=candidate_responses,
                dispute_draft=dispute_draft_response,
                requires_customer_action=requires_action,
            )

            duration_ms = int((time.perf_counter() - started) * 1000)
            now = utc_now()
            cas = db.execute(
                update(MessageProcessRecord)
                .where(
                    MessageProcessRecord.id == record_id,
                    MessageProcessRecord.status == "PROCESSING",
                    MessageProcessRecord.lease_token == claimed_lease_token,
                    MessageProcessRecord.lease_expires_at > now,
                )
                .values(
                    status="COMPLETED",
                    context_version=context.context_version,
                    response_type=response_type.value,
                    result_state=conversation.current_state,
                    assistant_message_id=(
                        assistant_msg.id if assistant_msg is not None else None
                    ),
                    search_reference=search_reference,
                    response_payload=response.model_dump(mode="json"),
                    completed_at=now,
                )
            )
            if cas.rowcount == 0:
                db.rollback()
                EventService.record_event(
                    db,
                    conversation_id=conversation.id,
                    event_type=EventType.ORCHESTRATION_LEASE_EXPIRED,
                    event_status=EventStatus.FAILED,
                    input_summary=f"message_id={message.id}",
                    output_summary=(
                        "Rolled back late worker persistence after lease expiration or supersession"
                    ),
                    error_code="ORCHESTRATION_LEASE_EXPIRED",
                    duration_ms=duration_ms,
                )
                db.commit()
                raise ProcessLeaseExpiredError()

            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.ORCHESTRATION_COMPLETED,
                event_status=EventStatus.SUCCESS,
                input_summary=f"message_id={message.id}, context_version={context.context_version}",
                output_summary=(
                    f"state={state_before}->{conversation.current_state}, "
                    f"response_type={response_type.value}"
                ),
                duration_ms=duration_ms,
            )
            db.commit()
            return response
        except ProcessLeaseExpiredError:
            raise
        except DisputeLineError as exc:
            duration_ms = int((time.perf_counter() - started) * 1000)
            cls._mark_process_failed(
                db,
                conversation_id=conversation.id,
                record_id=record_id,
                lease_token=claimed_lease_token,
                error_code=exc.code,
                error_message=exc.message,
                duration_ms=duration_ms,
            )
            raise
        except SQLAlchemyError as exc:
            duration_ms = int((time.perf_counter() - started) * 1000)
            cls._mark_process_failed(
                db,
                conversation_id=conversation.id,
                record_id=record_id,
                lease_token=claimed_lease_token,
                error_code="ORCHESTRATION_PERSISTENCE_FAILED",
                error_message="Unable to persist orchestration results due to a storage error.",
                duration_ms=duration_ms,
            )
            raise DisputeLineError(
                code="ORCHESTRATION_PERSISTENCE_FAILED",
                message="Unable to persist orchestration results due to a storage error.",
                status_code=500,
            ) from exc
