from __future__ import annotations

import json
import re
from datetime import date, datetime, time, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.config import Settings, get_settings
from app.models.agent_event import AgentEvent
from app.models.conversation import Conversation
from app.models.dispute_case import DisputeCase
from app.models.dispute_confirmation import DisputeConfirmation
from app.models.dispute_draft import DisputeDraft
from app.models.message import Message
from app.models.message_process_record import MessageProcessRecord
from app.models.transaction_candidate import TransactionCandidate
from app.schemas.confirmation import ConfirmationStatus, DisputeCaseStatus, SIMULATION_NOTICE
from app.schemas.draft import DraftTransactionSnapshot
from app.schemas.ops import (
    OpsCandidateItem,
    OpsCaseDetailResponse,
    OpsCaseListResponse,
    OpsCaseSummary,
    OpsConfirmationItem,
    OpsConversationContextView,
    OpsConversationDetailResponse,
    OpsConversationListResponse,
    OpsConversationSummary,
    OpsDashboardResponse,
    OpsDraftHistoryItem,
    OpsEventItem,
    OpsEventListResponse,
    OpsGlobalEventListResponse,
    OpsMessageItem,
    OpsProcessingListResponse,
    OpsProcessingRecordItem,
)
from app.services.conversation_state_machine import TERMINAL_STATES, ConversationState
from app.services.event_service import EventStatus, EventType
from app.services.exceptions import (
    CaseNotFoundError,
    ConversationNotFoundError,
    OpsValidationError,
)
from app.services.sensitive_data import redact_sensitive_text

_TERMINAL_STATE_VALUES: tuple[str, ...] = tuple(sorted(state.value for state in TERMINAL_STATES))
_VALID_PROCESS_STATUSES: frozenset[str] = frozenset({"PROCESSING", "COMPLETED", "FAILED"})
_DETAIL_COLLECTION_CAP = 200
_CASE_DETAIL_EVENT_CAP = 200

_DB_URI_PATTERN = re.compile(
    r"(?i)\b(?:sqlite|postgres(?:ql)?|mysql|mariadb|mssql|mongodb)(?:\+[a-z0-9_]+)?://[^\s\"'<>]+"
)
_BEARER_PATTERN = re.compile(r"(?i)(?<![A-Za-z0-9])Bearer\s+[A-Za-z0-9._~+/=-]{6,}")
_TRACEBACK_BLOCK_PATTERN = re.compile(r"(?s)Traceback \(most recent call last\):.*")
_TRACE_FRAME_PATTERN = re.compile(r'File\s+"[^"]+",\s+line\s+\d+(?:,\s+in\s+\S+)?')

_DASHBOARD_METRIC_DEFINITIONS: dict[str, str] = {
    "total_conversations": "Entity count: total persisted conversations across all workflow states.",
    "nonterminal_conversations": (
        "Current outstanding work: conversations whose current_state is neither COMPLETED nor CANCELLED."
    ),
    "total_cases": "Entity count: total simulated DisputeCase records persisted after explicit confirmation.",
    "total_transaction_searches": (
        "Event count: executed search completions recorded as TRANSACTION_SEARCH_COMPLETED or "
        "TRANSACTION_SEARCH_EMPTY (excludes cached orchestration replays)."
    ),
    "pending_confirmations": (
        "Current outstanding work: DisputeConfirmation records currently in PENDING status."
    ),
    "total_agent_events": "Event count: total persisted AgentEvent rows across all conversations.",
    "total_processing_attempts": (
        "Unique attempts count: sum of attempt_count across MessageProcessRecord rows "
        "(includes initial claims, retries after failure, and expired-lease recoveries)."
    ),
    "failed_processing_attempts": (
        "Historical attempt failures (event count): ORCHESTRATION_FAILED + ORCHESTRATION_LEASE_EXPIRED "
        "events; each orchestration attempt emits at most one terminal failure event."
    ),
    "active_processing_records": (
        "Current outstanding work: unique messages currently holding a PROCESSING record."
    ),
    "unresolved_failed_processing_records": (
        "Current outstanding work: unique messages whose latest MessageProcessRecord remains in FAILED status."
    ),
    "failed_understanding_attempts": (
        "Historical AI failures (event count): UNDERSTANDING_FAILED + INVALID_MODEL_OUTPUT events."
    ),
    "validation_failures": (
        "Event count: VALIDATION_FAILED events across input, transition, search, and draft checks."
    ),
    "unique_conversations_with_failures": (
        "Unique conversations affected: distinct conversation_id count having at least one FAILED AgentEvent."
    ),
    "processing_records_by_status": (
        "Current status distribution across unique MessageProcessRecord rows (one per customer message)."
    ),
}


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _extract_configured_secrets(app_settings: Settings | None) -> tuple[str, ...]:
    resolved = app_settings or get_settings()
    secrets: list[str] = []
    for attr in ("ops_api_key", "gemini_api_key"):
        secret_obj = getattr(resolved, attr, None)
        if secret_obj is not None:
            raw = secret_obj.get_secret_value().strip()
            if len(raw) >= 6:
                secrets.append(raw)
    return tuple(secrets)


def _sanitize_ops_text(
    value: str | None,
    *,
    configured_secrets: tuple[str, ...] = (),
    _allow_json_unwrap: bool = True,
) -> str | None:
    """Recursively scrub credentials, DB URIs, Bearer tokens, and tracebacks before ops output."""
    if value is None:
        return None
    if _allow_json_unwrap:
        stripped = value.strip()
        if stripped.startswith(("{", "[")):
            try:
                parsed = json.loads(stripped)
            except ValueError:
                parsed = None
            if isinstance(parsed, (dict, list)):
                # Unwrap serialized JSON summaries so \uXXXX escapes and \" quotes cannot hide secrets.
                sanitized_nested = _sanitize_json_value(
                    parsed, configured_secrets=configured_secrets
                )
                return json.dumps(sanitized_nested, ensure_ascii=False)
    cleaned = redact_sensitive_text(value)
    for secret in configured_secrets:
        if secret in cleaned:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = _BEARER_PATTERN.sub("Bearer [REDACTED]", cleaned)
    cleaned = _DB_URI_PATTERN.sub("[REDACTED_DB_URL]", cleaned)
    cleaned = _TRACEBACK_BLOCK_PATTERN.sub("[REDACTED_TRACEBACK]", cleaned)
    cleaned = _TRACE_FRAME_PATTERN.sub("[REDACTED_TRACE_FRAME]", cleaned)
    return cleaned


def _sanitize_json_value(
    value: Any,
    *,
    configured_secrets: tuple[str, ...] = (),
) -> Any:
    if isinstance(value, str):
        return _sanitize_ops_text(
            value, configured_secrets=configured_secrets, _allow_json_unwrap=False
        )
    if isinstance(value, list):
        return [_sanitize_json_value(item, configured_secrets=configured_secrets) for item in value]
    if isinstance(value, dict):
        return {
            str(
                _sanitize_ops_text(
                    str(k), configured_secrets=configured_secrets, _allow_json_unwrap=False
                )
            ): _sanitize_json_value(v, configured_secrets=configured_secrets)
            for k, v in value.items()
        }
    return value


def _parse_date_or_datetime_bound(
    raw_value: str | None,
    *,
    field_name: str,
    is_end: bool,
) -> datetime | None:
    if raw_value is None:
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        raise OpsValidationError(f"Query parameter '{field_name}' must not be blank.")

    if len(cleaned) == 10 and cleaned[4] == "-" and cleaned[7] == "-":
        try:
            parsed_date = date.fromisoformat(cleaned)
        except ValueError as exc:
            raise OpsValidationError(
                f"Query parameter '{field_name}' must be an ISO date or UTC datetime."
            ) from exc
        bound_time = time.max if is_end else time.min
        return datetime.combine(parsed_date, bound_time, tzinfo=timezone.utc)

    try:
        parsed_dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    except ValueError as exc:
        raise OpsValidationError(
            f"Query parameter '{field_name}' must be an ISO date or UTC datetime."
        ) from exc
    if parsed_dt.tzinfo is None:
        return parsed_dt.replace(tzinfo=timezone.utc)
    return parsed_dt.astimezone(timezone.utc)


def _validate_date_range(
    created_from: str | None,
    created_to: str | None,
) -> tuple[datetime | None, datetime | None]:
    start_dt = _parse_date_or_datetime_bound(
        created_from, field_name="created_from", is_end=False
    )
    end_dt = _parse_date_or_datetime_bound(
        created_to, field_name="created_to", is_end=True
    )
    if start_dt is not None and end_dt is not None and start_dt > end_dt:
        raise OpsValidationError(
            "Query parameter 'created_from' must not be after 'created_to'."
        )
    return start_dt, end_dt


def _build_snapshot(
    raw_snapshot: dict[str, Any] | None,
    *,
    configured_secrets: tuple[str, ...] = (),
) -> DraftTransactionSnapshot | None:
    if not raw_snapshot or not isinstance(raw_snapshot, dict):
        return None
    sanitized = _sanitize_json_value(raw_snapshot, configured_secrets=configured_secrets)
    allowed_keys = set(DraftTransactionSnapshot.model_fields.keys())
    filtered = {k: v for k, v in sanitized.items() if k in allowed_keys}
    return DraftTransactionSnapshot.model_validate(filtered)


def _parse_event_filters(
    *,
    event_type: str | None,
    event_status: str | None,
) -> list[Any]:
    """Validate optional EventType / EventStatus query filters uniformly."""
    filters: list[Any] = []
    if event_type is not None and event_type.strip():
        normalized_type = event_type.strip().upper()
        try:
            EventType(normalized_type)
        except ValueError as exc:
            raise OpsValidationError(
                f"Unsupported event_type filter '{event_type}'."
            ) from exc
        filters.append(AgentEvent.event_type == normalized_type)

    if event_status is not None and event_status.strip():
        normalized_status = event_status.strip().upper()
        try:
            EventStatus(normalized_status)
        except ValueError as exc:
            raise OpsValidationError(
                f"Unsupported event_status filter '{event_status}'."
            ) from exc
        filters.append(AgentEvent.event_status == normalized_status)

    return filters


def _to_event_item(
    event: AgentEvent,
    *,
    session_reference: str,
    configured_secrets: tuple[str, ...] = (),
) -> OpsEventItem:
    return OpsEventItem(
        event_id=event.id,
        conversation_id=event.conversation_id,
        session_reference=_sanitize_ops_text(session_reference, configured_secrets=configured_secrets) or "",
        event_type=event.event_type,
        event_status=event.event_status,
        input_summary=_sanitize_ops_text(event.input_summary, configured_secrets=configured_secrets),
        output_summary=_sanitize_ops_text(event.output_summary, configured_secrets=configured_secrets),
        error_code=_sanitize_ops_text(event.error_code, configured_secrets=configured_secrets),
        duration_ms=event.duration_ms,
        created_at=event.created_at,
    )


def _to_case_summary(
    case: DisputeCase,
    *,
    session_reference: str,
    configured_secrets: tuple[str, ...] = (),
) -> OpsCaseSummary:
    snapshot = case.transaction_snapshot if isinstance(case.transaction_snapshot, dict) else {}
    raw_merchant = snapshot.get("merchant")
    raw_tx_ref = snapshot.get("transaction_reference")
    return OpsCaseSummary(
        case_reference=_sanitize_ops_text(case.case_reference, configured_secrets=configured_secrets) or "",
        status=case.status,
        is_simulated=bool(case.is_simulated),
        simulation_notice=SIMULATION_NOTICE,
        issue_category=_sanitize_ops_text(case.issue_category, configured_secrets=configured_secrets) or "",
        disputed_amount=case.disputed_amount,
        currency=case.currency,
        confirmed_draft_version=case.confirmed_draft_version,
        draft_reference=_sanitize_ops_text(case.draft_reference, configured_secrets=configured_secrets),
        conversation_id=case.conversation_id,
        session_reference=_sanitize_ops_text(session_reference, configured_secrets=configured_secrets) or "",
        merchant=(
            _sanitize_ops_text(str(raw_merchant), configured_secrets=configured_secrets)
            if raw_merchant is not None
            else None
        ),
        transaction_reference=(
            _sanitize_ops_text(str(raw_tx_ref), configured_secrets=configured_secrets)
            if raw_tx_ref is not None
            else None
        ),
        created_at=case.created_at,
        confirmed_at=case.confirmed_at,
    )


def _to_processing_item(
    record: MessageProcessRecord,
    *,
    session_reference: str,
    configured_secrets: tuple[str, ...] = (),
) -> OpsProcessingRecordItem:
    return OpsProcessingRecordItem(
        process_id=record.id,
        conversation_id=record.conversation_id,
        session_reference=_sanitize_ops_text(session_reference, configured_secrets=configured_secrets) or "",
        message_id=record.message_id,
        message_reference=f"msg_{record.message_id}",
        status=record.status,
        attempt_count=record.attempt_count,
        context_version=record.context_version,
        response_type=_sanitize_ops_text(record.response_type, configured_secrets=configured_secrets),
        result_state=_sanitize_ops_text(record.result_state, configured_secrets=configured_secrets),
        assistant_message_id=record.assistant_message_id,
        search_reference=_sanitize_ops_text(record.search_reference, configured_secrets=configured_secrets),
        error_code=_sanitize_ops_text(record.error_code, configured_secrets=configured_secrets),
        processing_started_at=record.processing_started_at,
        lease_expires_at=record.lease_expires_at,
        created_at=record.created_at,
        completed_at=record.completed_at,
    )


class OpsService:
    """Strictly read-only SQLAlchemy service powering the Operations Console APIs."""

    @staticmethod
    def get_dashboard(db: Session) -> OpsDashboardResponse:
        """Compute operational aggregates directly from SQL queries without double-counting."""
        conv_state_counts: dict[str, int] = {state.value: 0 for state in ConversationState}
        state_rows = db.execute(
            select(Conversation.current_state, func.count(Conversation.id)).group_by(
                Conversation.current_state
            )
        ).all()
        total_conversations = 0
        nonterminal_conversations = 0
        for state_name, cnt in state_rows:
            count_int = int(cnt)
            conv_state_counts[state_name] = count_int
            total_conversations += count_int
            if state_name not in _TERMINAL_STATE_VALUES:
                nonterminal_conversations += count_int

        cases_by_status: dict[str, int] = {status.value: 0 for status in DisputeCaseStatus}
        case_rows = db.execute(
            select(DisputeCase.status, func.count(DisputeCase.id)).group_by(DisputeCase.status)
        ).all()
        total_cases = 0
        for case_status, cnt in case_rows:
            count_int = int(cnt)
            cases_by_status[case_status] = count_int
            total_cases += count_int

        confirmations_by_status: dict[str, int] = {
            status.value: 0 for status in ConfirmationStatus
        }
        conf_rows = db.execute(
            select(
                DisputeConfirmation.status,
                func.count(DisputeConfirmation.id),
            ).group_by(DisputeConfirmation.status)
        ).all()
        for conf_status, cnt in conf_rows:
            confirmations_by_status[conf_status] = int(cnt)

        event_rows = db.execute(
            select(AgentEvent.event_type, func.count(AgentEvent.id)).group_by(
                AgentEvent.event_type
            )
        ).all()
        event_counts_by_type = {event_type: int(cnt) for event_type, cnt in event_rows}
        total_agent_events = sum(event_counts_by_type.values())
        total_transaction_searches = (
            event_counts_by_type.get(EventType.TRANSACTION_SEARCH_COMPLETED.value, 0)
            + event_counts_by_type.get(EventType.TRANSACTION_SEARCH_EMPTY.value, 0)
        )
        failed_processing_attempts = (
            event_counts_by_type.get(EventType.ORCHESTRATION_FAILED.value, 0)
            + event_counts_by_type.get(EventType.ORCHESTRATION_LEASE_EXPIRED.value, 0)
        )
        failed_understanding_attempts = (
            event_counts_by_type.get(EventType.UNDERSTANDING_FAILED.value, 0)
            + event_counts_by_type.get(EventType.INVALID_MODEL_OUTPUT.value, 0)
        )
        validation_failures = event_counts_by_type.get(EventType.VALIDATION_FAILED.value, 0)

        unique_conversations_with_failures = int(
            db.scalar(
                select(func.count(func.distinct(AgentEvent.conversation_id))).where(
                    AgentEvent.event_status == EventStatus.FAILED.value
                )
            )
            or 0
        )

        processing_records_by_status: dict[str, int] = {
            "PROCESSING": 0,
            "COMPLETED": 0,
            "FAILED": 0,
        }
        proc_rows = db.execute(
            select(
                MessageProcessRecord.status,
                func.count(MessageProcessRecord.id),
                func.coalesce(func.sum(MessageProcessRecord.attempt_count), 0),
            ).group_by(MessageProcessRecord.status)
        ).all()
        total_processing_attempts = 0
        for proc_status, cnt, attempts_sum in proc_rows:
            processing_records_by_status[proc_status] = int(cnt)
            total_processing_attempts += int(attempts_sum or 0)

        return OpsDashboardResponse(
            simulation_notice=SIMULATION_NOTICE,
            total_conversations=total_conversations,
            nonterminal_conversations=nonterminal_conversations,
            conversations_by_state=conv_state_counts,
            total_cases=total_cases,
            cases_by_status=cases_by_status,
            total_transaction_searches=total_transaction_searches,
            confirmations_by_status=confirmations_by_status,
            pending_confirmations=confirmations_by_status.get(
                ConfirmationStatus.PENDING.value, 0
            ),
            total_agent_events=total_agent_events,
            total_processing_attempts=total_processing_attempts,
            failed_processing_attempts=failed_processing_attempts,
            active_processing_records=processing_records_by_status.get("PROCESSING", 0),
            unresolved_failed_processing_records=processing_records_by_status.get("FAILED", 0),
            failed_understanding_attempts=failed_understanding_attempts,
            validation_failures=validation_failures,
            unique_conversations_with_failures=unique_conversations_with_failures,
            processing_records_by_status=processing_records_by_status,
            metric_definitions=dict(_DASHBOARD_METRIC_DEFINITIONS),
        )

    @staticmethod
    def list_cases(
        db: Session,
        *,
        limit: int = 20,
        offset: int = 0,
        case_reference: str | None = None,
        status: str | None = None,
        issue_category: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
        sort_by: str = "created_at",
        sort_order: str = "desc",
        app_settings: Settings | None = None,
    ) -> OpsCaseListResponse:
        """Return paginated, filtered, deterministically sorted simulated dispute cases."""
        configured_secrets = _extract_configured_secrets(app_settings)
        start_dt, end_dt = _validate_date_range(created_from, created_to)
        filters = []

        if case_reference is not None and case_reference.strip():
            escaped = _escape_like(case_reference.strip().upper())
            filters.append(func.upper(DisputeCase.case_reference).like(f"%{escaped}%", escape="\\"))

        if status is not None and status.strip():
            filters.append(func.upper(DisputeCase.status) == status.strip().upper())

        if issue_category is not None and issue_category.strip():
            filters.append(
                func.upper(DisputeCase.issue_category) == issue_category.strip().upper()
            )

        if start_dt is not None:
            filters.append(DisputeCase.created_at >= start_dt)
        if end_dt is not None:
            filters.append(DisputeCase.created_at <= end_dt)

        total = int(
            db.scalar(select(func.count(DisputeCase.id)).where(*filters)) or 0
        )

        sort_column_map = {
            "created_at": DisputeCase.created_at,
            "confirmed_at": DisputeCase.confirmed_at,
            "disputed_amount": DisputeCase.disputed_amount,
            "case_reference": DisputeCase.case_reference,
        }
        primary_col = sort_column_map[sort_by]
        if sort_order == "asc":
            order_clauses = (primary_col.asc(), DisputeCase.id.asc())
        else:
            order_clauses = (primary_col.desc(), DisputeCase.id.desc())

        rows = (
            db.scalars(
                select(DisputeCase)
                .options(joinedload(DisputeCase.conversation))
                .where(*filters)
                .order_by(*order_clauses)
                .offset(offset)
                .limit(limit)
            )
            .unique()
            .all()
        )
        items = [
            _to_case_summary(
                case,
                session_reference=case.conversation.session_reference,
                configured_secrets=configured_secrets,
            )
            for case in rows
        ]
        return OpsCaseListResponse(
            simulation_notice=SIMULATION_NOTICE,
            items=items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(items)) < total,
        )

    @staticmethod
    def get_case_detail(
        db: Session,
        *,
        case_reference: str,
        app_settings: Settings | None = None,
    ) -> OpsCaseDetailResponse:
        """Return sanitized read-only detail and bounded lifecycle events for a simulated case."""
        configured_secrets = _extract_configured_secrets(app_settings)
        cleaned_ref = case_reference.strip().upper()
        if not cleaned_ref:
            raise CaseNotFoundError()

        case = db.scalar(
            select(DisputeCase)
            .options(joinedload(DisputeCase.conversation))
            .where(func.upper(DisputeCase.case_reference) == cleaned_ref)
        )
        if case is None:
            raise CaseNotFoundError()

        session_reference = case.conversation.session_reference
        events = db.scalars(
            select(AgentEvent)
            .where(AgentEvent.conversation_id == case.conversation_id)
            .order_by(AgentEvent.created_at.asc(), AgentEvent.id.asc())
            .limit(_CASE_DETAIL_EVENT_CAP)
        ).all()

        return OpsCaseDetailResponse(
            case_reference=_sanitize_ops_text(case.case_reference, configured_secrets=configured_secrets) or "",
            status=case.status,
            is_simulated=bool(case.is_simulated),
            simulation_notice=SIMULATION_NOTICE,
            created_at=case.created_at,
            confirmed_at=case.confirmed_at,
            conversation_id=case.conversation_id,
            session_reference=_sanitize_ops_text(session_reference, configured_secrets=configured_secrets) or "",
            draft_id=case.draft_id,
            draft_reference=_sanitize_ops_text(case.draft_reference, configured_secrets=configured_secrets),
            confirmed_draft_version=case.confirmed_draft_version,
            issue_category=_sanitize_ops_text(case.issue_category, configured_secrets=configured_secrets) or "",
            disputed_amount=case.disputed_amount,
            currency=case.currency,
            requested_resolution=_sanitize_ops_text(
                case.requested_resolution, configured_secrets=configured_secrets
            ),
            explanation=_sanitize_ops_text(case.explanation, configured_secrets=configured_secrets) or "",
            structured_summary=_sanitize_ops_text(
                case.structured_summary, configured_secrets=configured_secrets
            ),
            transaction_snapshot=_build_snapshot(
                case.transaction_snapshot, configured_secrets=configured_secrets
            ),
            lifecycle_events=[
                _to_event_item(
                    event,
                    session_reference=session_reference,
                    configured_secrets=configured_secrets,
                )
                for event in events
            ],
        )

    @staticmethod
    def list_conversations(
        db: Session,
        *,
        limit: int = 20,
        offset: int = 0,
        state: str | None = None,
        session_reference: str | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
        sort_by: str = "updated_at",
        sort_order: str = "desc",
        app_settings: Settings | None = None,
    ) -> OpsConversationListResponse:
        """Return paginated conversations with batched message/event/case counts (no N+1)."""
        configured_secrets = _extract_configured_secrets(app_settings)
        start_dt, end_dt = _validate_date_range(created_from, created_to)
        filters = []

        if state is not None and state.strip():
            normalized_state = state.strip().upper()
            try:
                ConversationState(normalized_state)
            except ValueError as exc:
                raise OpsValidationError(
                    f"Unsupported conversation state filter '{state}'."
                ) from exc
            filters.append(Conversation.current_state == normalized_state)

        if session_reference is not None and session_reference.strip():
            escaped = _escape_like(session_reference.strip())
            filters.append(
                Conversation.session_reference.like(f"%{escaped}%", escape="\\")
            )

        if start_dt is not None:
            filters.append(Conversation.created_at >= start_dt)
        if end_dt is not None:
            filters.append(Conversation.created_at <= end_dt)

        total = int(
            db.scalar(select(func.count(Conversation.id)).where(*filters)) or 0
        )

        sort_column_map = {
            "created_at": Conversation.created_at,
            "updated_at": Conversation.updated_at,
            "id": Conversation.id,
        }
        primary_col = sort_column_map[sort_by]
        if sort_order == "asc":
            order_clauses = (primary_col.asc(), Conversation.id.asc())
        else:
            order_clauses = (primary_col.desc(), Conversation.id.desc())

        convs = db.scalars(
            select(Conversation)
            .where(*filters)
            .order_by(*order_clauses)
            .offset(offset)
            .limit(limit)
        ).all()

        if not convs:
            return OpsConversationListResponse(
                items=[],
                total=total,
                limit=limit,
                offset=offset,
                has_more=False,
            )

        conv_ids = [conv.id for conv in convs]
        message_counts = {
            conv_id: int(cnt)
            for conv_id, cnt in db.execute(
                select(Message.conversation_id, func.count(Message.id))
                .where(Message.conversation_id.in_(conv_ids))
                .group_by(Message.conversation_id)
            ).all()
        }
        event_counts = {
            conv_id: int(cnt)
            for conv_id, cnt in db.execute(
                select(AgentEvent.conversation_id, func.count(AgentEvent.id))
                .where(AgentEvent.conversation_id.in_(conv_ids))
                .group_by(AgentEvent.conversation_id)
            ).all()
        }
        case_refs = {
            conv_id: _sanitize_ops_text(case_ref, configured_secrets=configured_secrets)
            for conv_id, case_ref in db.execute(
                select(DisputeCase.conversation_id, DisputeCase.case_reference).where(
                    DisputeCase.conversation_id.in_(conv_ids)
                )
            ).all()
        }

        items = [
            OpsConversationSummary(
                conversation_id=conv.id,
                session_reference=_sanitize_ops_text(
                    conv.session_reference, configured_secrets=configured_secrets
                )
                or "",
                current_state=conv.current_state,
                status=conv.status,
                is_terminal=conv.current_state in _TERMINAL_STATE_VALUES,
                created_at=conv.created_at,
                updated_at=conv.updated_at,
                message_count=message_counts.get(conv.id, 0),
                event_count=event_counts.get(conv.id, 0),
                has_case=conv.id in case_refs,
                case_reference=case_refs.get(conv.id),
            )
            for conv in convs
        ]
        return OpsConversationListResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(items)) < total,
        )

    @staticmethod
    def get_conversation_detail(
        db: Session,
        *,
        conversation_id: int,
        message_limit: int = 100,
        message_offset: int = 0,
        event_limit: int = 100,
        event_offset: int = 0,
        app_settings: Settings | None = None,
    ) -> OpsConversationDetailResponse:
        """Return bounded, sanitized lifecycle inspection view for a single conversation."""
        configured_secrets = _extract_configured_secrets(app_settings)
        conv = (
            db.scalars(
                select(Conversation)
                .options(
                    selectinload(Conversation.context),
                    selectinload(Conversation.dispute_cases),
                )
                .where(Conversation.id == conversation_id)
            )
            .unique()
            .first()
        )
        if conv is None:
            raise ConversationNotFoundError()

        session_ref = conv.session_reference
        context_view: OpsConversationContextView | None = None
        if conv.context is not None:
            ctx = conv.context
            context_view = OpsConversationContextView(
                context_version=ctx.context_version,
                issue_category=_sanitize_ops_text(
                    ctx.issue_category, configured_secrets=configured_secrets
                ),
                merchant=_sanitize_ops_text(
                    ctx.merchant, configured_secrets=configured_secrets
                ),
                amount=ctx.amount,
                currency=ctx.currency,
                transaction_date=(
                    ctx.transaction_date.isoformat() if ctx.transaction_date is not None else None
                ),
                payment_method=ctx.payment_method,
                description=_sanitize_ops_text(
                    ctx.description, configured_secrets=configured_secrets
                ),
                fields_requiring_clarification=[
                    str(item)
                    for item in _sanitize_json_value(
                        list(ctx.fields_requiring_clarification or []),
                        configured_secrets=configured_secrets,
                    )
                ],
                field_provenance=_sanitize_json_value(
                    ctx.field_provenance or {}, configured_secrets=configured_secrets
                ),
                latest_customer_message_id=ctx.latest_customer_message_id,
                updated_at=ctx.updated_at,
            )

        case_summary: OpsCaseSummary | None = None
        if conv.dispute_cases:
            case_summary = _to_case_summary(
                conv.dispute_cases[0],
                session_reference=session_ref,
                configured_secrets=configured_secrets,
            )

        # Bounded chronological queries prevent unbounded memory/payload growth on long sessions.
        messages_total = int(
            db.scalar(
                select(func.count(Message.id)).where(
                    Message.conversation_id == conversation_id
                )
            )
            or 0
        )
        msg_rows = db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
            .offset(message_offset)
            .limit(message_limit)
        ).all()
        messages = [
            OpsMessageItem(
                message_id=msg.id,
                role=msg.role,
                content=_sanitize_ops_text(msg.content, configured_secrets=configured_secrets) or "",
                created_at=msg.created_at,
            )
            for msg in msg_rows
        ]

        candidates_total = int(
            db.scalar(
                select(func.count(TransactionCandidate.id)).where(
                    TransactionCandidate.conversation_id == conversation_id
                )
            )
            or 0
        )
        cand_rows = (
            db.scalars(
                select(TransactionCandidate)
                .options(joinedload(TransactionCandidate.transaction))
                .where(TransactionCandidate.conversation_id == conversation_id)
                .order_by(TransactionCandidate.created_at.asc(), TransactionCandidate.id.asc())
                .limit(_DETAIL_COLLECTION_CAP)
            )
            .unique()
            .all()
        )
        candidates = [
            OpsCandidateItem(
                candidate_id=cand.id,
                search_reference=_sanitize_ops_text(
                    cand.search_reference, configured_secrets=configured_secrets
                )
                or "",
                candidate_status=cand.status,
                match_score=cand.match_score,
                match_reasons=[
                    str(_sanitize_json_value(r, configured_secrets=configured_secrets))
                    for r in (cand.match_reasons or [])
                ],
                transaction_reference=_sanitize_ops_text(
                    cand.transaction.transaction_reference,
                    configured_secrets=configured_secrets,
                )
                or "",
                merchant=_sanitize_ops_text(
                    cand.transaction.merchant, configured_secrets=configured_secrets
                )
                or "",
                amount=cand.transaction.amount,
                currency=cand.transaction.currency,
                payment_method=cand.transaction.payment_method,
                transaction_date=cand.transaction.transaction_date,
                transaction_status=cand.transaction.status,
                created_at=cand.created_at,
                selected_at=cand.selected_at,
            )
            for cand in cand_rows
        ]

        drafts_total = int(
            db.scalar(
                select(func.count(DisputeDraft.id)).where(
                    DisputeDraft.conversation_id == conversation_id
                )
            )
            or 0
        )
        draft_rows = db.scalars(
            select(DisputeDraft)
            .where(DisputeDraft.conversation_id == conversation_id)
            .order_by(DisputeDraft.draft_version.asc(), DisputeDraft.id.asc())
            .limit(_DETAIL_COLLECTION_CAP)
        ).all()
        draft_history = [
            OpsDraftHistoryItem(
                draft_id=draft.id,
                draft_reference=_sanitize_ops_text(
                    draft.draft_reference, configured_secrets=configured_secrets
                ),
                draft_version=draft.draft_version,
                status=draft.status,
                issue_category=_sanitize_ops_text(
                    draft.issue_category, configured_secrets=configured_secrets
                )
                or "",
                explanation=_sanitize_ops_text(
                    draft.explanation, configured_secrets=configured_secrets
                )
                or "",
                structured_summary=_sanitize_ops_text(
                    draft.structured_summary, configured_secrets=configured_secrets
                ),
                expected_outcome=_sanitize_ops_text(
                    draft.expected_outcome, configured_secrets=configured_secrets
                ),
                actual_outcome=_sanitize_ops_text(
                    draft.actual_outcome, configured_secrets=configured_secrets
                ),
                timeline_details=_sanitize_ops_text(
                    draft.timeline_details, configured_secrets=configured_secrets
                ),
                merchant_contacted=draft.merchant_contacted,
                merchant_contact_details=_sanitize_ops_text(
                    draft.merchant_contact_details, configured_secrets=configured_secrets
                ),
                refund_reversal_details=_sanitize_ops_text(
                    draft.refund_reversal_details, configured_secrets=configured_secrets
                ),
                requested_resolution=_sanitize_ops_text(
                    draft.requested_resolution, configured_secrets=configured_secrets
                ),
                missing_or_unknown_fields=[
                    str(item)
                    for item in _sanitize_json_value(
                        list(draft.missing_or_unknown_fields or []),
                        configured_secrets=configured_secrets,
                    )
                ],
                field_provenance=_sanitize_json_value(
                    draft.field_provenance or {}, configured_secrets=configured_secrets
                ),
                transaction_snapshot=_build_snapshot(
                    draft.transaction_snapshot, configured_secrets=configured_secrets
                ),
                created_at=draft.created_at,
                updated_at=draft.updated_at,
            )
            for draft in draft_rows
        ]

        confirmations_total = int(
            db.scalar(
                select(func.count(DisputeConfirmation.id)).where(
                    DisputeConfirmation.conversation_id == conversation_id
                )
            )
            or 0
        )
        conf_rows = db.scalars(
            select(DisputeConfirmation)
            .where(DisputeConfirmation.conversation_id == conversation_id)
            .order_by(DisputeConfirmation.created_at.asc(), DisputeConfirmation.id.asc())
            .limit(_DETAIL_COLLECTION_CAP)
        ).all()
        confirmations = [
            OpsConfirmationItem(
                confirmation_id=conf.id,
                draft_id=conf.draft_id,
                draft_version=conf.draft_version,
                status=conf.status,
                dispute_case_id=conf.dispute_case_id,
                created_at=conf.created_at,
                expires_at=conf.expires_at,
                confirmed_at=conf.confirmed_at,
                cancelled_at=conf.cancelled_at,
                invalidated_at=conf.invalidated_at,
            )
            for conf in conf_rows
        ]

        events_total = int(
            db.scalar(
                select(func.count(AgentEvent.id)).where(
                    AgentEvent.conversation_id == conversation_id
                )
            )
            or 0
        )
        event_rows = db.scalars(
            select(AgentEvent)
            .where(AgentEvent.conversation_id == conversation_id)
            .order_by(AgentEvent.created_at.asc(), AgentEvent.id.asc())
            .offset(event_offset)
            .limit(event_limit)
        ).all()
        events = [
            _to_event_item(
                event,
                session_reference=session_ref,
                configured_secrets=configured_secrets,
            )
            for event in event_rows
        ]

        processing_records_total = int(
            db.scalar(
                select(func.count(MessageProcessRecord.id)).where(
                    MessageProcessRecord.conversation_id == conversation_id
                )
            )
            or 0
        )
        proc_rows = db.scalars(
            select(MessageProcessRecord)
            .where(MessageProcessRecord.conversation_id == conversation_id)
            .order_by(MessageProcessRecord.created_at.asc(), MessageProcessRecord.id.asc())
            .limit(_DETAIL_COLLECTION_CAP)
        ).all()
        processing_records = [
            _to_processing_item(
                proc,
                session_reference=session_ref,
                configured_secrets=configured_secrets,
            )
            for proc in proc_rows
        ]

        return OpsConversationDetailResponse(
            simulation_notice=SIMULATION_NOTICE,
            conversation_id=conv.id,
            session_reference=_sanitize_ops_text(session_ref, configured_secrets=configured_secrets) or "",
            current_state=conv.current_state,
            status=conv.status,
            is_terminal=conv.current_state in _TERMINAL_STATE_VALUES,
            created_at=conv.created_at,
            updated_at=conv.updated_at,
            extracted_context=context_view,
            case=case_summary,
            messages=messages,
            messages_total=messages_total,
            messages_limit=message_limit,
            messages_offset=message_offset,
            messages_has_more=(message_offset + len(messages)) < messages_total,
            transaction_candidates=candidates,
            transaction_candidates_total=candidates_total,
            transaction_candidates_has_more=len(candidates) < candidates_total,
            draft_history=draft_history,
            draft_history_total=drafts_total,
            draft_history_has_more=len(draft_history) < drafts_total,
            confirmations=confirmations,
            confirmations_total=confirmations_total,
            confirmations_has_more=len(confirmations) < confirmations_total,
            events=events,
            events_total=events_total,
            events_limit=event_limit,
            events_offset=event_offset,
            events_has_more=(event_offset + len(events)) < events_total,
            processing_records=processing_records,
            processing_records_total=processing_records_total,
            processing_records_has_more=len(processing_records) < processing_records_total,
        )

    @staticmethod
    def list_conversation_events(
        db: Session,
        *,
        conversation_id: int,
        limit: int = 50,
        offset: int = 0,
        event_type: str | None = None,
        event_status: str | None = None,
        app_settings: Settings | None = None,
    ) -> OpsEventListResponse:
        """Return paginated, filtered chronological events for a conversation."""
        configured_secrets = _extract_configured_secrets(app_settings)
        conv_row = db.execute(
            select(Conversation.id, Conversation.session_reference).where(
                Conversation.id == conversation_id
            )
        ).first()
        if conv_row is None:
            raise ConversationNotFoundError()
        session_reference = str(conv_row[1])

        filters = [
            AgentEvent.conversation_id == conversation_id,
            *_parse_event_filters(event_type=event_type, event_status=event_status),
        ]

        total = int(
            db.scalar(select(func.count(AgentEvent.id)).where(*filters)) or 0
        )
        rows = db.scalars(
            select(AgentEvent)
            .where(*filters)
            .order_by(AgentEvent.created_at.asc(), AgentEvent.id.asc())
            .offset(offset)
            .limit(limit)
        ).all()

        items = [
            _to_event_item(
                event,
                session_reference=session_reference,
                configured_secrets=configured_secrets,
            )
            for event in rows
        ]
        return OpsEventListResponse(
            conversation_id=conversation_id,
            session_reference=_sanitize_ops_text(
                session_reference, configured_secrets=configured_secrets
            )
            or "",
            items=items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(items)) < total,
        )

    @staticmethod
    def list_events(
        db: Session,
        *,
        limit: int = 100,
        offset: int = 0,
        event_type: str | None = None,
        event_status: str | None = None,
        conversation_id: int | None = None,
        created_from: str | None = None,
        created_to: str | None = None,
        app_settings: Settings | None = None,
    ) -> OpsGlobalEventListResponse:
        """Return paginated, filtered global agent events newest-first with no N+1 queries."""
        configured_secrets = _extract_configured_secrets(app_settings)
        start_dt, end_dt = _validate_date_range(created_from, created_to)
        filters = _parse_event_filters(event_type=event_type, event_status=event_status)

        if conversation_id is not None:
            filters.append(AgentEvent.conversation_id == conversation_id)

        if start_dt is not None:
            filters.append(AgentEvent.created_at >= start_dt)
        if end_dt is not None:
            filters.append(AgentEvent.created_at <= end_dt)

        total = int(
            db.scalar(select(func.count(AgentEvent.id)).where(*filters)) or 0
        )
        rows = (
            db.scalars(
                select(AgentEvent)
                .options(joinedload(AgentEvent.conversation))
                .where(*filters)
                .order_by(AgentEvent.created_at.desc(), AgentEvent.id.desc())
                .offset(offset)
                .limit(limit)
            )
            .unique()
            .all()
        )
        items = [
            _to_event_item(
                event,
                session_reference=event.conversation.session_reference,
                configured_secrets=configured_secrets,
            )
            for event in rows
        ]
        return OpsGlobalEventListResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(items)) < total,
        )

    @staticmethod
    def list_processing_records(
        db: Session,
        *,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
        conversation_id: int | None = None,
        has_error: bool | None = None,
        app_settings: Settings | None = None,
    ) -> OpsProcessingListResponse:
        """Return paginated processing records without exposing lease tokens or payloads."""
        configured_secrets = _extract_configured_secrets(app_settings)
        filters = []
        if status is not None and status.strip():
            normalized_status = status.strip().upper()
            if normalized_status not in _VALID_PROCESS_STATUSES:
                raise OpsValidationError(
                    f"Unsupported processing status filter '{status}'."
                )
            filters.append(MessageProcessRecord.status == normalized_status)

        if conversation_id is not None:
            filters.append(MessageProcessRecord.conversation_id == conversation_id)

        if has_error is True:
            filters.append(
                or_(
                    MessageProcessRecord.error_code.is_not(None),
                    MessageProcessRecord.status == "FAILED",
                )
            )
        elif has_error is False:
            filters.append(MessageProcessRecord.error_code.is_(None))
            filters.append(MessageProcessRecord.status != "FAILED")

        total = int(
            db.scalar(select(func.count(MessageProcessRecord.id)).where(*filters)) or 0
        )
        rows = (
            db.scalars(
                select(MessageProcessRecord)
                .options(joinedload(MessageProcessRecord.conversation))
                .where(*filters)
                .order_by(
                    MessageProcessRecord.created_at.desc(),
                    MessageProcessRecord.id.desc(),
                )
                .offset(offset)
                .limit(limit)
            )
            .unique()
            .all()
        )
        items = [
            _to_processing_item(
                rec,
                session_reference=rec.conversation.session_reference,
                configured_secrets=configured_secrets,
            )
            for rec in rows
        ]
        return OpsProcessingListResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(items)) < total,
        )
