from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.routes.conversations import get_owned_conversation_dep
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.models.conversation import Conversation
from app.schemas.transaction_search import (
    SelectedTransactionSummary,
    TransactionCandidateResponse,
    TransactionSearchRequest,
    TransactionSearchResponse,
    TransactionSelectRequest,
    TransactionSelectResponse,
)
from app.services.transaction_search_service import TransactionSearchService

router = APIRouter(
    prefix="/api/v1/conversations/{session_reference}/transactions",
    tags=["transactions"],
)


@router.post("/search", response_model=TransactionSearchResponse)
def search_transactions(
    payload: TransactionSearchRequest,
    conversation: Conversation = Depends(get_owned_conversation_dep),
    db: Session = Depends(get_db),
    app_settings: Settings = Depends(get_settings),
) -> TransactionSearchResponse:
    """Search synthetic transactions scoped to the conversation's authorized account."""
    search_reference, candidates = TransactionSearchService.search_transactions(
        db,
        conversation,
        payload,
        app_settings=app_settings,
    )

    response_candidates = [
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

    if response_candidates:
        status_message = (
            f"Found {len(response_candidates)} plausible matching transaction(s). "
            "Please select the transaction you want to dispute."
        )
    else:
        status_message = (
            "No matching transactions met the minimum threshold for the supplied criteria. "
            "Please refine your search details and try again."
        )

    return TransactionSearchResponse(
        session_reference=conversation.session_reference,
        current_state=conversation.current_state,
        search_reference=search_reference,
        candidate_count=len(response_candidates),
        candidates=response_candidates,
        message=status_message,
    )


@router.post("/select", response_model=TransactionSelectResponse)
def select_transaction(
    payload: TransactionSelectRequest,
    conversation: Conversation = Depends(get_owned_conversation_dep),
    db: Session = Depends(get_db),
) -> TransactionSelectResponse:
    """Validate and record explicit customer selection of a persisted candidate."""
    selected = TransactionSearchService.select_candidate(
        db,
        conversation,
        search_reference=payload.search_reference,
        candidate_id=payload.candidate_id,
    )
    tx = selected.transaction
    return TransactionSelectResponse(
        session_reference=conversation.session_reference,
        current_state=conversation.current_state,
        search_reference=selected.search_reference,
        selected_candidate_id=selected.id,
        transaction=SelectedTransactionSummary(
            transaction_reference=tx.transaction_reference,
            merchant=tx.merchant,
            amount=tx.amount,
            currency=tx.currency,
            payment_method=tx.payment_method,
            transaction_date=tx.transaction_date,
            status=tx.status,
        ),
    )
