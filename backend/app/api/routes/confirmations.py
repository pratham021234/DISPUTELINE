from __future__ import annotations

from fastapi import APIRouter, Body, Depends, status
from sqlalchemy.orm import Session

from app.api.routes.conversations import get_owned_conversation_dep
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.models.conversation import Conversation
from app.schemas.confirmation import (
    ConfirmationCancelRequest,
    ConfirmationCancelResponse,
    ConfirmationConfirmRequest,
    ConfirmationIntentResponse,
    ConfirmationStatusResponse,
    DisputeCaseResponse,
)
from app.services.dispute_confirmation_service import DisputeConfirmationService

router = APIRouter(prefix="/api/v1/conversations/{session_reference}", tags=["confirmations"])


@router.post(
    "/confirmation",
    response_model=ConfirmationIntentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_confirmation_intent(
    conversation: Conversation = Depends(get_owned_conversation_dep),
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
) -> ConfirmationIntentResponse:
    """Create a pending confirmation bound to the exact current complete draft."""
    return DisputeConfirmationService.request_confirmation(
        db,
        conversation,
        app_settings=app_settings,
    )


@router.get("/confirmation", response_model=ConfirmationStatusResponse)
def get_confirmation_status(
    conversation: Conversation = Depends(get_owned_conversation_dep),
    db: Session = Depends(get_db),
) -> ConfirmationStatusResponse:
    """Retrieve the current confirmation status without exposing raw confirmation tokens."""
    return DisputeConfirmationService.get_confirmation_status(db, conversation)


@router.post("/confirmation/confirm", response_model=DisputeCaseResponse)
def confirm_dispute(
    payload: ConfirmationConfirmRequest,
    conversation: Conversation = Depends(get_owned_conversation_dep),
    db: Session = Depends(get_db),
) -> DisputeCaseResponse:
    """Validate and atomically consume a pending confirmation to create a simulated dispute case."""
    return DisputeConfirmationService.confirm_and_create_case(
        db,
        conversation,
        confirmation_reference=payload.confirmation_reference,
    )


@router.post("/confirmation/cancel", response_model=ConfirmationCancelResponse)
def cancel_confirmation(
    payload: ConfirmationCancelRequest | None = Body(default=None),
    conversation: Conversation = Depends(get_owned_conversation_dep),
    db: Session = Depends(get_db),
) -> ConfirmationCancelResponse:
    """Cancel a pending confirmation safely and return to DRAFT_REVIEW without creating a case."""
    return DisputeConfirmationService.cancel_confirmation(db, conversation, payload)


@router.get("/case", response_model=DisputeCaseResponse)
def get_dispute_case(
    conversation: Conversation = Depends(get_owned_conversation_dep),
    db: Session = Depends(get_db),
) -> DisputeCaseResponse:
    """Retrieve the simulated dispute case associated with an owned conversation."""
    return DisputeConfirmationService.get_dispute_case(db, conversation)
