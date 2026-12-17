from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.routes.conversations import get_owned_conversation_dep
from app.core.database import get_db
from app.models.conversation import Conversation
from app.schemas.draft import (
    DisputeDraftResponse,
    DraftCorrectionRequest,
    DraftCorrectionResponse,
    ExplanationWorkflowStatusResponse,
)
from app.services.dispute_draft_service import DisputeDraftService

router = APIRouter(prefix="/api/v1/conversations/{session_reference}", tags=["drafts"])


@router.get("/draft", response_model=DisputeDraftResponse)
def get_dispute_draft(
    conversation: Conversation = Depends(get_owned_conversation_dep),
    db: Session = Depends(get_db),
) -> DisputeDraftResponse:
    """Retrieve the active structured dispute draft for an owned conversation."""
    return DisputeDraftService.get_current_draft_response(db, conversation)


@router.patch("/draft", response_model=DraftCorrectionResponse)
def correct_dispute_draft(
    payload: DraftCorrectionRequest,
    conversation: Conversation = Depends(get_owned_conversation_dep),
    db: Session = Depends(get_db),
) -> DraftCorrectionResponse:
    """Apply validated customer corrections to editable draft fields only."""
    return DisputeDraftService.apply_structured_correction(db, conversation, payload)


@router.get("/explanation-status", response_model=ExplanationWorkflowStatusResponse)
def get_explanation_status(
    conversation: Conversation = Depends(get_owned_conversation_dep),
    db: Session = Depends(get_db),
) -> ExplanationWorkflowStatusResponse:
    """Inspect current explanation collection progress and draft readiness."""
    return DisputeDraftService.get_workflow_status(db, conversation)
