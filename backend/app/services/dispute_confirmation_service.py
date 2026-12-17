from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from app.core.config import Settings, get_settings
from app.models.base import utc_now
from app.models.conversation import Conversation
from app.models.conversation_context import ConversationContext
from app.models.demo_account import DemoAccount
from app.models.dispute_case import DisputeCase
from app.models.dispute_confirmation import DisputeConfirmation
from app.models.dispute_draft import DisputeDraft
from app.models.transaction import Transaction
from app.schemas.confirmation import (
    ConfirmationCancelRequest,
    ConfirmationCancelResponse,
    ConfirmationIntentResponse,
    ConfirmationStatus,
    ConfirmationStatusResponse,
    DisputeCaseResponse,
    DisputeCaseStatus,
    SIMULATION_NOTICE,
)
from app.schemas.draft import DraftStatus, DraftTransactionSnapshot
from app.services.conversation_state_machine import (
    TERMINAL_STATES,
    ConversationState,
    ConversationStateMachine,
)
from app.services.dispute_draft_service import (
    DisputeDraftService,
    _default_explanation_state,
    build_transaction_snapshot,
)
from app.services.event_service import EventService, EventStatus, EventType
from app.services.exceptions import (
    CaseNotFoundError,
    ConfirmationConflictError,
    ConfirmationNotFoundError,
    ConversationTerminalError,
    DisputeLineError,
    DraftNotFoundError,
)
from app.services.message_service import MessageService

_TERMINAL_STATE_VALUES: frozenset[str] = frozenset(state.value for state in TERMINAL_STATES)
_INTENT_ALLOWED_STATES: frozenset[str] = frozenset(
    {
        ConversationState.DRAFT_REVIEW.value,
        ConversationState.CONFIRMATION.value,
    }
)


def hash_confirmation_reference(raw_reference: str) -> str:
    """Return the SHA-256 hex digest used to store and match confirmation references safely."""
    return hashlib.sha256(raw_reference.encode("utf-8")).hexdigest()


def _snapshot_to_schema(snapshot_raw: dict[str, Any], tx: Transaction) -> DraftTransactionSnapshot:
    return DraftTransactionSnapshot(
        transaction_reference=str(snapshot_raw["transaction_reference"]),
        merchant=str(snapshot_raw["merchant"]),
        amount=Decimal(str(snapshot_raw["amount"])),
        currency=str(snapshot_raw["currency"]),
        payment_method=str(snapshot_raw["payment_method"]),
        transaction_date=tx.transaction_date,
        status=str(snapshot_raw["status"]),
        description=str(snapshot_raw["description"]),
    )


class DisputeConfirmationService:
    """Backend service managing explicit customer confirmation and simulated case creation."""

    @staticmethod
    def invalidate_pending_confirmations(
        db: Session,
        conversation: Conversation,
        *,
        reason: str,
    ) -> int:
        """Invalidate any active PENDING confirmation(s) inside the caller's transaction."""
        now = utc_now()
        res = db.execute(
            update(DisputeConfirmation)
            .where(
                DisputeConfirmation.conversation_id == conversation.id,
                DisputeConfirmation.status == ConfirmationStatus.PENDING.value,
            )
            .values(
                status=ConfirmationStatus.INVALIDATED.value,
                invalidated_at=now,
            )
        )
        if res.rowcount > 0:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.CONFIRMATION_INVALIDATED,
                event_status=EventStatus.SUCCESS,
                input_summary=f"invalidated_count={res.rowcount}",
                output_summary=reason,
            )
        return int(res.rowcount or 0)

    @classmethod
    def _build_case_response(
        cls,
        case: DisputeCase,
        *,
        session_reference: str,
        account_reference: str,
        current_state: str,
        selected_tx: Transaction,
        assistant_message: str | None = None,
    ) -> DisputeCaseResponse:
        snap_raw = case.transaction_snapshot or build_transaction_snapshot(selected_tx)
        return DisputeCaseResponse(
            case_reference=case.case_reference,
            session_reference=session_reference,
            account_reference=account_reference,
            current_state=current_state,
            draft_reference=case.draft_reference,
            confirmed_draft_version=case.confirmed_draft_version or 1,
            confirmed_content_hash=case.confirmed_content_hash or "",
            selected_transaction=_snapshot_to_schema(snap_raw, selected_tx),
            issue_category=case.issue_category,
            customer_explanation=case.explanation,
            structured_summary=case.structured_summary,
            requested_resolution=case.requested_resolution,
            disputed_amount=(
                case.disputed_amount if case.disputed_amount is not None else selected_tx.amount
            ),
            currency=case.currency or selected_tx.currency,
            status=case.status,
            is_simulated=case.is_simulated,
            simulation_notice=SIMULATION_NOTICE,
            created_at=case.created_at,
            confirmed_at=case.confirmed_at or case.created_at,
            assistant_message=assistant_message,
        )

    @classmethod
    def request_confirmation(
        cls,
        db: Session,
        conversation: Conversation,
        *,
        app_settings: Settings | None = None,
    ) -> ConfirmationIntentResponse:
        """Create a pending confirmation bound to the exact current complete draft (never creates a case)."""
        resolved_settings = app_settings or get_settings()

        if conversation.current_state in _TERMINAL_STATE_VALUES:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary="confirmation_intent",
                output_summary=f"Rejected confirmation intent in terminal state '{conversation.current_state}'",
                error_code="CONVERSATION_TERMINAL_STATE",
            )
            db.commit()
            raise ConversationTerminalError(conversation.current_state)

        if conversation.current_state not in _INTENT_ALLOWED_STATES:
            err = ConfirmationConflictError(
                f"Confirmation review is not permitted in state '{conversation.current_state}'.",
                error_code="INVALID_STATE_FOR_CONFIRMATION",
            )
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"state={conversation.current_state}",
                output_summary=err.message,
                error_code=err.code,
            )
            db.commit()
            raise err

        existing_case = db.scalar(
            select(DisputeCase).where(DisputeCase.conversation_id == conversation.id)
        )
        if existing_case is not None:
            raise ConfirmationConflictError(
                "A simulated dispute case already exists for this conversation.",
                error_code="CASE_ALREADY_EXISTS",
            )

        selected_tx = DisputeDraftService.get_verified_selected_transaction(db, conversation)
        active_draft = DisputeDraftService.get_active_draft(db, conversation.id)
        if active_draft is None:
            raise DraftNotFoundError()

        if active_draft.status != DraftStatus.READY_FOR_REVIEW.value or not active_draft.content_hash:
            err = ConfirmationConflictError(
                "Only a complete dispute draft in READY_FOR_REVIEW status can proceed to confirmation.",
                error_code="INCOMPLETE_DRAFT_CANNOT_CONFIRM",
            )
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"draft_version={active_draft.draft_version}",
                output_summary=err.message,
                error_code=err.code,
            )
            db.commit()
            raise err

        context = db.scalar(
            select(ConversationContext).where(
                ConversationContext.conversation_id == conversation.id
            )
        )
        if context is not None:
            state = _default_explanation_state(context)
            conflicts = [
                fname
                for fname, meta in state.get("provenance", {}).items()
                if isinstance(meta, dict) and meta.get("status") == "CONFLICT"
            ]
            is_complete, missing = DisputeDraftService.assess_explanation_completeness(
                context, state, conflicts=conflicts, cleared_this_turn=[]
            )
            if not is_complete:
                raise ConfirmationConflictError(
                    f"Dispute draft is incomplete ({', '.join(missing)}) and cannot be confirmed.",
                    error_code="INCOMPLETE_DRAFT_CANNOT_CONFIRM",
                )

        try:
            now = utc_now()
            expires_at = now + timedelta(seconds=resolved_settings.confirmation_ttl_seconds)

            # Supersede/invalidate any prior PENDING intent cleanly so hashed tokens never need storage in plaintext.
            cls.invalidate_pending_confirmations(
                db,
                conversation,
                reason="Replaced by newer confirmation review request",
            )
            db.flush()

            raw_reference = f"conf_{secrets.token_hex(16)}"
            ref_hash = hash_confirmation_reference(raw_reference)

            confirmation = DisputeConfirmation(
                reference_hash=ref_hash,
                conversation_id=conversation.id,
                draft_id=active_draft.id,
                draft_version=active_draft.draft_version,
                draft_content_hash=active_draft.content_hash,
                transaction_id=selected_tx.id,
                status=ConfirmationStatus.PENDING.value,
                created_at=now,
                expires_at=expires_at,
            )
            db.add(confirmation)
            db.flush()

            if conversation.current_state == ConversationState.DRAFT_REVIEW.value:
                ConversationStateMachine.transition(
                    db,
                    conversation,
                    ConversationState.CONFIRMATION,
                    reason=(
                        f"Prepared explicit confirmation for draft v{active_draft.draft_version}"
                    ),
                )

            MessageService.add_assistant_message(
                db,
                conversation,
                content=(
                    f"Please review your dispute draft (Version {active_draft.draft_version}) for "
                    f"{selected_tx.merchant} ({selected_tx.currency} {selected_tx.amount:.2f}). "
                    "Submit explicit confirmation to create your simulated dispute case, or cancel to keep editing."
                ),
                commit=False,
            )
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.CONFIRMATION_REQUESTED,
                event_status=EventStatus.SUCCESS,
                input_summary=f"draft_ref={active_draft.draft_reference}, version={active_draft.draft_version}",
                output_summary=(
                    f"status=PENDING, tx_ref={selected_tx.transaction_reference}, is_simulated=true"
                ),
            )
            db.commit()
            db.refresh(confirmation)

            snap_raw = active_draft.transaction_snapshot or build_transaction_snapshot(selected_tx)
            return ConfirmationIntentResponse(
                confirmation_reference=raw_reference,
                session_reference=conversation.session_reference,
                current_state=conversation.current_state,
                status=ConfirmationStatus.PENDING,
                draft_reference=active_draft.draft_reference,
                draft_version=active_draft.draft_version,
                draft_content_hash=active_draft.content_hash,
                selected_transaction=_snapshot_to_schema(snap_raw, selected_tx),
                issue_category=active_draft.issue_category,
                customer_explanation=active_draft.explanation,
                structured_summary=active_draft.structured_summary,
                requested_resolution=active_draft.requested_resolution,
                created_at=confirmation.created_at,
                expires_at=confirmation.expires_at,
            )
        except DisputeLineError:
            db.rollback()
            raise
        except SQLAlchemyError as exc:
            db.rollback()
            raise DisputeLineError(
                code="CONFIRMATION_INTENT_FAILED",
                message="Unable to prepare confirmation review due to a storage error.",
                status_code=500,
            ) from exc

    @staticmethod
    def get_confirmation_status(
        db: Session,
        conversation: Conversation,
    ) -> ConfirmationStatusResponse:
        """Return the latest confirmation status without exposing any raw confirmation reference."""
        latest = db.scalar(
            select(DisputeConfirmation)
            .options(
                joinedload(DisputeConfirmation.draft),
                joinedload(DisputeConfirmation.dispute_case),
            )
            .where(DisputeConfirmation.conversation_id == conversation.id)
            .order_by(DisputeConfirmation.created_at.desc(), DisputeConfirmation.id.desc())
            .limit(1)
        )
        if latest is None:
            return ConfirmationStatusResponse(
                has_confirmation=False,
                session_reference=conversation.session_reference,
                current_state=conversation.current_state,
            )

        effective_status = latest.status
        if effective_status == ConfirmationStatus.PENDING.value and latest.expires_at <= utc_now():
            effective_status = ConfirmationStatus.EXPIRED.value

        return ConfirmationStatusResponse(
            has_confirmation=True,
            session_reference=conversation.session_reference,
            current_state=conversation.current_state,
            status=ConfirmationStatus(effective_status),
            draft_reference=latest.draft.draft_reference if latest.draft is not None else None,
            draft_version=latest.draft_version,
            draft_content_hash=latest.draft_content_hash,
            created_at=latest.created_at,
            expires_at=latest.expires_at,
            confirmed_at=latest.confirmed_at,
            cancelled_at=latest.cancelled_at,
            invalidated_at=latest.invalidated_at,
            case_reference=(
                latest.dispute_case.case_reference if latest.dispute_case is not None else None
            ),
        )

    @classmethod
    def _replay_existing_case_for_confirmation(
        cls,
        db: Session,
        conversation: Conversation,
        conf: DisputeConfirmation,
    ) -> DisputeCaseResponse:
        existing_case = db.scalar(
            select(DisputeCase)
            .options(joinedload(DisputeCase.account), joinedload(DisputeCase.transaction))
            .where(
                DisputeCase.id == conf.dispute_case_id,
                DisputeCase.conversation_id == conversation.id,
            )
        )
        if existing_case is None or existing_case.transaction is None:
            raise CaseNotFoundError()
        acct = existing_case.account or db.scalar(
            select(DemoAccount).where(DemoAccount.id == conversation.account_id)
        )
        if acct is None or existing_case.account_id != conversation.account_id:
            raise ConfirmationConflictError(
                "Case is outside the authorized account scope.",
                error_code="ACCOUNT_SCOPE_VIOLATION",
                status_code=403,
            )
        return cls._build_case_response(
            existing_case,
            session_reference=conversation.session_reference,
            account_reference=acct.account_reference,
            current_state=conversation.current_state,
            selected_tx=existing_case.transaction,
        )

    @classmethod
    def confirm_and_create_case(
        cls,
        db: Session,
        conversation: Conversation,
        *,
        confirmation_reference: str,
    ) -> DisputeCaseResponse:
        """Consume a valid pending confirmation atomically and create one simulated dispute case."""
        ref_hash = hash_confirmation_reference(confirmation_reference)
        conf = db.scalar(
            select(DisputeConfirmation).where(
                DisputeConfirmation.conversation_id == conversation.id,
                DisputeConfirmation.reference_hash == ref_hash,
            )
        )
        if conf is None:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary="confirm_case",
                output_summary="Rejected unknown or cross-session confirmation reference",
                error_code="CONFIRMATION_NOT_FOUND",
            )
            db.commit()
            raise ConfirmationNotFoundError()

        # Idempotent replay of an already completed confirmation returns the exact same case.
        if conf.status == ConfirmationStatus.CONFIRMED.value and conf.dispute_case_id is not None:
            return cls._replay_existing_case_for_confirmation(db, conversation, conf)

        if conversation.current_state == ConversationState.CANCELLED.value:
            raise ConversationTerminalError(conversation.current_state)

        if conf.status == ConfirmationStatus.CANCELLED.value:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"confirmation_id={conf.id}",
                output_summary="Rejected cancelled confirmation",
                error_code="CONFIRMATION_CANCELLED",
            )
            db.commit()
            raise ConfirmationConflictError(
                "This confirmation has been cancelled and cannot create a case.",
                error_code="CONFIRMATION_CANCELLED",
            )

        if conf.status == ConfirmationStatus.INVALIDATED.value:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"confirmation_id={conf.id}",
                output_summary="Rejected invalidated confirmation",
                error_code="CONFIRMATION_INVALIDATED",
            )
            db.commit()
            raise ConfirmationConflictError(
                "This confirmation was invalidated because the draft changed or was superseded.",
                error_code="CONFIRMATION_INVALIDATED",
            )

        now = utc_now()
        if conf.status == ConfirmationStatus.EXPIRED.value or (
            conf.status == ConfirmationStatus.PENDING.value and conf.expires_at <= now
        ):
            if conf.status == ConfirmationStatus.PENDING.value:
                db.execute(
                    update(DisputeConfirmation)
                    .where(
                        DisputeConfirmation.id == conf.id,
                        DisputeConfirmation.status == ConfirmationStatus.PENDING.value,
                    )
                    .values(status=ConfirmationStatus.EXPIRED.value)
                )
                if conversation.current_state == ConversationState.CONFIRMATION.value:
                    ConversationStateMachine.transition(
                        db,
                        conversation,
                        ConversationState.DRAFT_REVIEW,
                        reason="Pending confirmation expired; returning to draft review",
                    )
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.CONFIRMATION_EXPIRED,
                event_status=EventStatus.FAILED,
                input_summary=f"confirmation_id={conf.id}",
                output_summary="Rejected expired confirmation without creating a case",
                error_code="CONFIRMATION_EXPIRED",
            )
            db.commit()
            raise ConfirmationConflictError(
                "This confirmation has expired. Please request a new confirmation from draft review.",
                error_code="CONFIRMATION_EXPIRED",
            )

        if conversation.current_state != ConversationState.CONFIRMATION.value:
            err = ConfirmationConflictError(
                f"Cannot confirm a dispute while conversation is in state '{conversation.current_state}'.",
                error_code="INVALID_STATE_FOR_CONFIRMATION",
            )
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"state={conversation.current_state}",
                output_summary=err.message,
                error_code=err.code,
            )
            db.commit()
            raise err

        selected_tx = DisputeDraftService.get_verified_selected_transaction(db, conversation)
        if selected_tx.id != conf.transaction_id:
            db.execute(
                update(DisputeConfirmation)
                .where(
                    DisputeConfirmation.id == conf.id,
                    DisputeConfirmation.status == ConfirmationStatus.PENDING.value,
                )
                .values(status=ConfirmationStatus.INVALIDATED.value, invalidated_at=now)
            )
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.CONFIRMATION_INVALIDATED,
                event_status=EventStatus.FAILED,
                input_summary=f"confirmation_id={conf.id}",
                output_summary="Invalidated confirmation due to selected transaction mismatch",
                error_code="STALE_CONFIRMATION_TRANSACTION",
            )
            db.commit()
            raise ConfirmationConflictError(
                "Selected transaction no longer matches the confirmation snapshot.",
                error_code="STALE_CONFIRMATION_TRANSACTION",
            )

        active_draft = DisputeDraftService.get_active_draft(db, conversation.id)
        if (
            active_draft is None
            or active_draft.id != conf.draft_id
            or active_draft.draft_version != conf.draft_version
            or active_draft.content_hash != conf.draft_content_hash
            or active_draft.status != DraftStatus.READY_FOR_REVIEW.value
        ):
            db.execute(
                update(DisputeConfirmation)
                .where(
                    DisputeConfirmation.id == conf.id,
                    DisputeConfirmation.status == ConfirmationStatus.PENDING.value,
                )
                .values(status=ConfirmationStatus.INVALIDATED.value, invalidated_at=now)
            )
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.CONFIRMATION_INVALIDATED,
                event_status=EventStatus.FAILED,
                input_summary=f"conf_ver={conf.draft_version}",
                output_summary="Invalidated stale confirmation because draft version/hash changed",
                error_code="STALE_CONFIRMATION_DRAFT",
            )
            db.commit()
            raise ConfirmationConflictError(
                "The dispute draft changed since confirmation was requested. Please review the latest draft and request a new confirmation.",
                error_code="STALE_CONFIRMATION_DRAFT",
            )

        acct = db.scalar(
            select(DemoAccount).where(DemoAccount.id == conversation.account_id)
        )
        if acct is None:
            raise ConfirmationConflictError(
                "Authorized synthetic account was not found.",
                error_code="DEMO_ACCOUNT_NOT_FOUND",
                status_code=503,
            )

        # Atomic CAS consumption of PENDING confirmation FIRST before any Domain writes.
        try:
            confirm_time = utc_now()
            cas = db.execute(
                update(DisputeConfirmation)
                .where(
                    DisputeConfirmation.id == conf.id,
                    DisputeConfirmation.conversation_id == conversation.id,
                    DisputeConfirmation.status == ConfirmationStatus.PENDING.value,
                    DisputeConfirmation.expires_at > confirm_time,
                )
                .values(
                    status=ConfirmationStatus.CONFIRMED.value,
                    confirmed_at=confirm_time,
                )
            )
            if cas.rowcount == 0:
                db.rollback()
                raced = db.scalar(
                    select(DisputeConfirmation).where(DisputeConfirmation.id == conf.id)
                )
                if (
                    raced is not None
                    and raced.status == ConfirmationStatus.CONFIRMED.value
                    and raced.dispute_case_id is not None
                ):
                    return cls._replay_existing_case_for_confirmation(db, conversation, raced)
                if raced is not None and raced.expires_at <= confirm_time:
                    raise ConfirmationConflictError(
                        "This confirmation has expired.",
                        error_code="CONFIRMATION_EXPIRED",
                    )
                raise ConfirmationConflictError(
                    "Confirmation is no longer pending and cannot be consumed.",
                    error_code="CONFIRMATION_CONFLICT",
                )

            case_reference = f"CASE-{secrets.token_hex(6).upper()}"
            snap_raw = active_draft.transaction_snapshot or build_transaction_snapshot(selected_tx)
            dispute_case = DisputeCase(
                conversation_id=conversation.id,
                account_id=conversation.account_id,
                transaction_id=selected_tx.id,
                draft_id=active_draft.id,
                draft_reference=active_draft.draft_reference,
                confirmed_draft_version=active_draft.draft_version,
                confirmed_content_hash=active_draft.content_hash,
                confirmation_id=conf.id,
                case_reference=case_reference,
                issue_category=active_draft.issue_category,
                explanation=active_draft.explanation,
                structured_summary=active_draft.structured_summary,
                transaction_snapshot=snap_raw,
                disputed_amount=selected_tx.amount,
                currency=selected_tx.currency,
                requested_resolution=active_draft.requested_resolution,
                status=DisputeCaseStatus.SUBMITTED.value,
                is_simulated=True,
                confirmed_at=confirm_time,
            )
            db.add(dispute_case)
            db.flush()

            db.execute(
                update(DisputeConfirmation)
                .where(DisputeConfirmation.id == conf.id)
                .values(dispute_case_id=dispute_case.id)
            )

            ConversationStateMachine.transition(
                db,
                conversation,
                ConversationState.COMPLETED,
                reason=f"Customer confirmed draft v{active_draft.draft_version}; created simulated case {case_reference}",
            )

            completion_msg_text = (
                f"Your simulated dispute case {case_reference} has been created for "
                f"{selected_tx.merchant} ({selected_tx.currency} {selected_tx.amount:.2f}, "
                f"draft Version {active_draft.draft_version}). "
                "Simulation notice: this record is for demonstration intake only and no real bank submission occurred."
            )
            MessageService.add_assistant_message(
                db,
                conversation,
                content=completion_msg_text,
                commit=False,
            )

            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.CONFIRMATION_CONFIRMED,
                event_status=EventStatus.SUCCESS,
                input_summary=f"draft_ref={active_draft.draft_reference}, version={active_draft.draft_version}",
                output_summary=f"confirmation_id={conf.id}, status=CONFIRMED",
            )
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.DISPUTE_CASE_CREATED,
                event_status=EventStatus.SUCCESS,
                input_summary=f"case_ref={case_reference}, confirmation_id={conf.id}",
                output_summary=(
                    f"status={dispute_case.status}, tx_ref={selected_tx.transaction_reference}, "
                    f"version={active_draft.draft_version}, is_simulated=true"
                ),
            )
            db.commit()
            db.refresh(dispute_case)
            return cls._build_case_response(
                dispute_case,
                session_reference=conversation.session_reference,
                account_reference=acct.account_reference,
                current_state=conversation.current_state,
                selected_tx=selected_tx,
                assistant_message=completion_msg_text,
            )
        except DisputeLineError:
            db.rollback()
            raise
        except IntegrityError as exc:
            db.rollback()
            raced = db.scalar(
                select(DisputeConfirmation).where(DisputeConfirmation.id == conf.id)
            )
            if (
                raced is not None
                and raced.status == ConfirmationStatus.CONFIRMED.value
                and raced.dispute_case_id is not None
            ):
                return cls._replay_existing_case_for_confirmation(db, conversation, raced)
            raise ConfirmationConflictError(
                "Unable to create case due to an existing case or confirmation conflict.",
                error_code="CASE_ALREADY_EXISTS",
            ) from exc
        except SQLAlchemyError as exc:
            db.rollback()
            raise DisputeLineError(
                code="CASE_CREATION_FAILED",
                message="Unable to create simulated dispute case due to a storage error.",
                status_code=500,
            ) from exc

    @classmethod
    def cancel_confirmation(
        cls,
        db: Session,
        conversation: Conversation,
        payload: ConfirmationCancelRequest | None = None,
    ) -> ConfirmationCancelResponse:
        """Cancel a pending confirmation safely and return to DRAFT_REVIEW without creating a case."""
        raw_ref = payload.confirmation_reference if payload is not None else None
        reason_note = payload.reason if payload is not None else None

        if raw_ref is not None:
            ref_hash = hash_confirmation_reference(raw_ref)
            conf = db.scalar(
                select(DisputeConfirmation).where(
                    DisputeConfirmation.conversation_id == conversation.id,
                    DisputeConfirmation.reference_hash == ref_hash,
                )
            )
        else:
            conf = db.scalar(
                select(DisputeConfirmation)
                .where(DisputeConfirmation.conversation_id == conversation.id)
                .order_by(DisputeConfirmation.created_at.desc(), DisputeConfirmation.id.desc())
                .limit(1)
            )

        if conf is None:
            raise ConfirmationNotFoundError()

        # Idempotent replay if already cancelled without intervening confirmation/completion.
        if conf.status == ConfirmationStatus.CANCELLED.value:
            return ConfirmationCancelResponse(
                session_reference=conversation.session_reference,
                current_state=conversation.current_state,
                status=ConfirmationStatus.CANCELLED,
                draft_version=conf.draft_version,
                assistant_message=(
                    f"Confirmation for draft Version {conf.draft_version} was already cancelled. "
                    "You can continue reviewing or editing your draft."
                ),
                case_created=False,
            )

        if conf.status != ConfirmationStatus.PENDING.value:
            raise ConfirmationConflictError(
                f"Only a pending confirmation can be cancelled (current status: {conf.status}).",
                error_code="CONFIRMATION_NOT_CANCELLABLE",
            )

        if conversation.current_state in _TERMINAL_STATE_VALUES:
            raise ConversationTerminalError(conversation.current_state)

        try:
            now = utc_now()
            cas = db.execute(
                update(DisputeConfirmation)
                .where(
                    DisputeConfirmation.id == conf.id,
                    DisputeConfirmation.conversation_id == conversation.id,
                    DisputeConfirmation.status == ConfirmationStatus.PENDING.value,
                )
                .values(
                    status=ConfirmationStatus.CANCELLED.value,
                    cancelled_at=now,
                )
            )
            if cas.rowcount == 0:
                db.rollback()
                raced = db.scalar(
                    select(DisputeConfirmation).where(DisputeConfirmation.id == conf.id)
                )
                if raced is not None and raced.status == ConfirmationStatus.CANCELLED.value:
                    return ConfirmationCancelResponse(
                        session_reference=conversation.session_reference,
                        current_state=conversation.current_state,
                        status=ConfirmationStatus.CANCELLED,
                        draft_version=raced.draft_version,
                        assistant_message=(
                            f"Confirmation for draft Version {raced.draft_version} was already cancelled."
                        ),
                        case_created=False,
                    )
                raise ConfirmationConflictError(
                    "Confirmation status changed concurrently and could not be cancelled.",
                    error_code="CONFIRMATION_NOT_CANCELLABLE",
                )

            if conversation.current_state == ConversationState.CONFIRMATION.value:
                ConversationStateMachine.transition(
                    db,
                    conversation,
                    ConversationState.DRAFT_REVIEW,
                    reason="Customer declined/cancelled pending confirmation; returned to draft review",
                )

            reply_text = (
                f"Confirmation cancelled for draft Version {conf.draft_version}. "
                "No dispute case was created, and you can continue reviewing or editing your draft."
            )
            MessageService.add_assistant_message(
                db,
                conversation,
                content=reply_text,
                commit=False,
            )
            summary = f"draft_version={conf.draft_version}, status=CANCELLED"
            if reason_note:
                summary = f"{summary}, reason_provided=true"
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.CONFIRMATION_CANCELLED,
                event_status=EventStatus.SUCCESS,
                input_summary=f"confirmation_id={conf.id}",
                output_summary=summary,
            )
            db.commit()
            return ConfirmationCancelResponse(
                session_reference=conversation.session_reference,
                current_state=conversation.current_state,
                status=ConfirmationStatus.CANCELLED,
                draft_version=conf.draft_version,
                assistant_message=reply_text,
                case_created=False,
            )
        except DisputeLineError:
            db.rollback()
            raise
        except SQLAlchemyError as exc:
            db.rollback()
            raise DisputeLineError(
                code="CONFIRMATION_CANCEL_FAILED",
                message="Unable to cancel confirmation due to a storage error.",
                status_code=500,
            ) from exc

    @classmethod
    def get_dispute_case(
        cls,
        db: Session,
        conversation: Conversation,
    ) -> DisputeCaseResponse:
        """Retrieve the simulated dispute case bound to an owned conversation and account."""
        dispute_case = db.scalar(
            select(DisputeCase)
            .options(joinedload(DisputeCase.account), joinedload(DisputeCase.transaction))
            .where(DisputeCase.conversation_id == conversation.id)
        )
        if dispute_case is None:
            raise CaseNotFoundError()
        if (
            dispute_case.account_id != conversation.account_id
            or dispute_case.transaction is None
            or dispute_case.transaction.account_id != conversation.account_id
        ):
            raise ConfirmationConflictError(
                "Dispute case is outside the authorized account scope.",
                error_code="ACCOUNT_SCOPE_VIOLATION",
                status_code=403,
            )
        acct = dispute_case.account or db.scalar(
            select(DemoAccount).where(DemoAccount.id == conversation.account_id)
        )
        if acct is None:
            raise ConfirmationConflictError(
                "Authorized synthetic account was not found.",
                error_code="DEMO_ACCOUNT_NOT_FOUND",
                status_code=503,
            )
        return cls._build_case_response(
            dispute_case,
            session_reference=conversation.session_reference,
            account_reference=acct.account_reference,
            current_state=conversation.current_state,
            selected_tx=dispute_case.transaction,
        )
