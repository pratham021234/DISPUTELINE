from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.schemas.ops import (
    OpsCaseDetailResponse,
    OpsCaseListResponse,
    OpsConversationDetailResponse,
    OpsConversationListResponse,
    OpsDashboardResponse,
    OpsEventListResponse,
    OpsGlobalEventListResponse,
    OpsProcessingListResponse,
)
from app.services.ops_auth import require_ops_auth
from app.services.ops_service import OpsService

router = APIRouter(
    prefix="/api/v1/ops",
    tags=["operations"],
    dependencies=[Depends(require_ops_auth)],
)


@router.get("/dashboard", response_model=OpsDashboardResponse)
def get_ops_dashboard(db: Session = Depends(get_db)) -> OpsDashboardResponse:
    """Return operational aggregates computed exclusively from persisted SQLite records."""
    return OpsService.get_dashboard(db)


@router.get("/cases", response_model=OpsCaseListResponse)
def list_ops_cases(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    case_reference: str | None = Query(default=None, max_length=64),
    status: str | None = Query(default=None, max_length=32),
    issue_category: str | None = Query(default=None, max_length=64),
    created_from: str | None = Query(default=None, max_length=40),
    created_to: str | None = Query(default=None, max_length=40),
    sort_by: Literal["created_at", "confirmed_at", "disputed_amount", "case_reference"] = Query(
        default="created_at"
    ),
    sort_order: Literal["asc", "desc"] = Query(default="desc"),
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
) -> OpsCaseListResponse:
    """List persisted simulated dispute cases with filtering, pagination, and deterministic sorting."""
    return OpsService.list_cases(
        db,
        limit=limit,
        offset=offset,
        case_reference=case_reference,
        status=status,
        issue_category=issue_category,
        created_from=created_from,
        created_to=created_to,
        sort_by=sort_by,
        sort_order=sort_order,
        app_settings=app_settings,
    )


@router.get("/cases/{case_reference}", response_model=OpsCaseDetailResponse)
def get_ops_case_detail(
    case_reference: str = Path(..., min_length=1, max_length=64),
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
) -> OpsCaseDetailResponse:
    """Retrieve detailed read-only inspection data and lifecycle events for a simulated dispute case."""
    return OpsService.get_case_detail(
        db, case_reference=case_reference, app_settings=app_settings
    )


@router.get("/conversations", response_model=OpsConversationListResponse)
def list_ops_conversations(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    state: str | None = Query(default=None, max_length=64),
    session_reference: str | None = Query(default=None, max_length=64),
    created_from: str | None = Query(default=None, max_length=40),
    created_to: str | None = Query(default=None, max_length=40),
    sort_by: Literal["created_at", "updated_at", "id"] = Query(default="updated_at"),
    sort_order: Literal["asc", "desc"] = Query(default="desc"),
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
) -> OpsConversationListResponse:
    """List customer dispute conversations with summary counts and deterministic ordering."""
    return OpsService.list_conversations(
        db,
        limit=limit,
        offset=offset,
        state=state,
        session_reference=session_reference,
        created_from=created_from,
        created_to=created_to,
        sort_by=sort_by,
        sort_order=sort_order,
        app_settings=app_settings,
    )


@router.get("/conversations/{conversation_id}", response_model=OpsConversationDetailResponse)
def get_ops_conversation_detail(
    conversation_id: int = Path(..., gt=0),
    message_limit: int = Query(default=100, ge=1, le=500),
    message_offset: int = Query(default=0, ge=0),
    event_limit: int = Query(default=100, ge=1, le=500),
    event_offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
) -> OpsConversationDetailResponse:
    """Inspect bounded read-only history for a conversation including drafts, events, and processing."""
    return OpsService.get_conversation_detail(
        db,
        conversation_id=conversation_id,
        message_limit=message_limit,
        message_offset=message_offset,
        event_limit=event_limit,
        event_offset=event_offset,
        app_settings=app_settings,
    )


@router.get("/conversations/{conversation_id}/events", response_model=OpsEventListResponse)
def list_ops_conversation_events(
    conversation_id: int = Path(..., gt=0),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    event_type: str | None = Query(default=None, max_length=64),
    event_status: str | None = Query(default=None, max_length=32),
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
) -> OpsEventListResponse:
    """Retrieve paginated, filterable chronological agent events for a conversation."""
    return OpsService.list_conversation_events(
        db,
        conversation_id=conversation_id,
        limit=limit,
        offset=offset,
        event_type=event_type,
        event_status=event_status,
        app_settings=app_settings,
    )


@router.get("/events", response_model=OpsGlobalEventListResponse)
def list_ops_events(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    event_type: str | None = Query(default=None, max_length=64),
    event_status: str | None = Query(default=None, max_length=32),
    conversation_id: int | None = Query(default=None, gt=0),
    created_from: str | None = Query(default=None, max_length=40),
    created_to: str | None = Query(default=None, max_length=40),
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
) -> OpsGlobalEventListResponse:
    """List persisted agent events across conversations with sanitized summaries."""
    return OpsService.list_events(
        db,
        limit=limit,
        offset=offset,
        event_type=event_type,
        event_status=event_status,
        conversation_id=conversation_id,
        created_from=created_from,
        created_to=created_to,
        app_settings=app_settings,
    )


@router.get("/processing", response_model=OpsProcessingListResponse)
def list_ops_processing_records(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status: str | None = Query(default=None, max_length=24),
    conversation_id: int | None = Query(default=None, gt=0),
    has_error: bool | None = Query(default=None),
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
) -> OpsProcessingListResponse:
    """Inspect paginated orchestration processing records and sanitized failure categories."""
    return OpsService.list_processing_records(
        db,
        limit=limit,
        offset=offset,
        status=status,
        conversation_id=conversation_id,
        has_error=has_error,
        app_settings=app_settings,
    )
