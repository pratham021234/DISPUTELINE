from __future__ import annotations

import hashlib
import json
import re
import secrets
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from app.models.base import utc_now
from app.models.conversation import Conversation
from app.models.conversation_context import ConversationContext
from app.models.dispute_confirmation import DisputeConfirmation
from app.models.dispute_draft import DisputeDraft
from app.models.message import Message
from app.models.transaction import Transaction
from app.models.transaction_candidate import TransactionCandidate
from app.schemas.draft import (
    DisputeDraftResponse,
    DraftCorrectionRequest,
    DraftCorrectionResponse,
    DraftStatus,
    DraftTransactionSnapshot,
    EDITABLE_DRAFT_FIELDS,
    ExplanationWorkflowStatusResponse,
)
from app.schemas.understanding import ExplanationInterpretation, IssueCategory
from app.services.conversation_state_machine import (
    TERMINAL_STATES,
    ConversationState,
    ConversationStateMachine,
)
from app.services.event_service import EventService, EventStatus, EventType
from app.services.exceptions import (
    ConversationTerminalError,
    DisputeLineError,
    DraftNotFoundError,
    DraftOperationError,
    DraftVersionConflictError,
    MessageValidationError,
)
from app.services.message_service import MessageService
from app.services.sensitive_data import (
    detect_credential_solicitation,
    detect_sensitive_data,
)

_TERMINAL_STATE_VALUES: frozenset[str] = frozenset(state.value for state in TERMINAL_STATES)
_DRAFT_ACTIVE_STATUSES: tuple[str, ...] = (
    DraftStatus.DRAFT.value,
    DraftStatus.READY_FOR_REVIEW.value,
    DraftStatus.INCOMPLETE.value,
)
_DRAFT_CORRECTION_STATES: frozenset[str] = frozenset(
    {
        ConversationState.DRAFT_REVIEW.value,
        ConversationState.EXPLANATION_COLLECTION.value,
        ConversationState.CONFIRMATION.value,
    }
)

_EXPLANATION_CORRECTION_CUE_PATTERN = re.compile(
    r"(?i)(?:"
    r"\b(?:actually|sorry|i\s+meant|correction|corrected|instead|"
    r"change\s+(?:it|that|my\s+\w+|the\s+\w+)\s+to|"
    r"update\s+(?:it|that|my\s+\w+|the\s+\w+)\s+to|"
    r"correct\s+(?:it|that|my\s+\w+|the\s+\w+)|rather)\b|"
    r"\bi\s+do\s*n['’]?t\s+want\b|"
    r"\bno\s*,\s*(?:it\s+was|that(?:'s|\s+is)|i\s+want)\b"
    r")"
)

_EXPLANATION_REJECTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "customer_explanation": re.compile(
        r"(?i)\b(?:(?:that|the|my)\s+explanation\s+(?:is\s+)?(?:incorrect|wrong|not\s+right)|"
        r"clear\s+(?:my\s+)?explanation)\b"
    ),
    "expected_outcome": re.compile(
        r"(?i)\b(?:(?:that|the)\s+expected\s+outcome\s+(?:is\s+)?(?:incorrect|wrong|not\s+right))\b"
    ),
    "actual_outcome": re.compile(
        r"(?i)\b(?:(?:that|the)\s+actual\s+outcome\s+(?:is\s+)?(?:incorrect|wrong|not\s+right))\b"
    ),
    "requested_resolution": re.compile(
        r"(?i)\b(?:(?:that|the)\s+(?:requested\s+)?resolution\s+(?:is\s+)?(?:incorrect|wrong|not\s+right)|"
        r"do\s*n['’]?t\s+want\s+(?:a\s+)?refund)\b"
    ),
    "merchant_contacted": re.compile(
        r"(?i)\b(?:wrong\s+merchant\s+contact|merchant\s+contact\s+(?:is\s+)?(?:incorrect|wrong))\b"
    ),
    "timeline_details": re.compile(
        r"(?i)\b(?:(?:that|the)\s+timeline\s+(?:is\s+)?(?:incorrect|wrong))\b"
    ),
}

_CONFLICT_TRACKED_TEXT_FIELDS: frozenset[str] = frozenset({"requested_resolution"})
_TEXT_EXPLANATION_FIELDS: tuple[str, ...] = (
    "expected_outcome",
    "actual_outcome",
    "timeline_details",
    "merchant_contact_details",
    "refund_reversal_details",
    "requested_resolution",
)


def _norm_text(value: object) -> str:
    return " ".join(str(value or "").lower().split())


def _has_explanation_correction_cue(text: str) -> bool:
    return bool(_EXPLANATION_CORRECTION_CUE_PATTERN.search(text))


def _extract_explanation_rejected_fields(text: str) -> set[str]:
    return {
        fname
        for fname, pattern in _EXPLANATION_REJECTION_PATTERNS.items()
        if pattern.search(text)
    }


def _default_explanation_state(context: ConversationContext) -> dict[str, Any]:
    raw = dict(context.explanation_state or {})
    return {
        "raw_customer_notes": list(raw.get("raw_customer_notes", [])),
        "customer_explanation": raw.get("customer_explanation"),
        "structured_summary": raw.get("structured_summary"),
        "expected_outcome": raw.get("expected_outcome"),
        "actual_outcome": raw.get("actual_outcome"),
        "timeline_details": raw.get("timeline_details"),
        "merchant_contacted": raw.get("merchant_contacted"),
        "merchant_contact_details": raw.get("merchant_contact_details"),
        "refund_reversal_details": raw.get("refund_reversal_details"),
        "requested_resolution": raw.get("requested_resolution"),
        "unknown_fields": list(raw.get("unknown_fields", [])),
        "ambiguous_fields": list(raw.get("ambiguous_fields", [])),
        "provenance": dict(raw.get("provenance", {})),
        "asked_clarification_keys": list(raw.get("asked_clarification_keys", [])),
    }


def build_transaction_snapshot(tx: Transaction) -> dict[str, Any]:
    """Create an immutable JSON-serializable snapshot strictly from a persisted Transaction."""
    return {
        "transaction_reference": tx.transaction_reference,
        "merchant": tx.merchant,
        "amount": f"{tx.amount:.2f}",
        "currency": tx.currency,
        "payment_method": tx.payment_method,
        "transaction_date": tx.transaction_date.isoformat(),
        "status": tx.status,
        "description": tx.description,
    }


def compute_draft_content_hash(
    *,
    transaction_snapshot: dict[str, Any],
    issue_category: str,
    customer_explanation: str,
    structured_summary: str | None,
    expected_outcome: str | None,
    actual_outcome: str | None,
    timeline_details: str | None,
    merchant_contacted: bool | None,
    merchant_contact_details: str | None,
    refund_reversal_details: str | None,
    requested_resolution: str | None,
    missing_or_unknown_fields: list[str],
) -> str:
    """Compute a deterministic SHA-256 fingerprint over all material draft contents."""
    canonical = {
        "transaction_snapshot": transaction_snapshot,
        "issue_category": issue_category,
        "customer_explanation": customer_explanation,
        "structured_summary": structured_summary,
        "expected_outcome": expected_outcome,
        "actual_outcome": actual_outcome,
        "timeline_details": timeline_details,
        "merchant_contacted": merchant_contacted,
        "merchant_contact_details": merchant_contact_details,
        "refund_reversal_details": refund_reversal_details,
        "requested_resolution": requested_resolution,
        "missing_or_unknown_fields": sorted(missing_or_unknown_fields),
    }
    encoded = json.dumps(canonical, sort_keys=True, ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class DisputeDraftService:
    """Backend service managing multi-turn explanation collection, draft creation, and revisions."""

    @staticmethod
    def get_verified_selected_transaction(
        db: Session,
        conversation: Conversation,
    ) -> Transaction:
        """Load and verify the customer-selected Transaction for this conversation and account."""
        selected = db.scalar(
            select(TransactionCandidate)
            .options(joinedload(TransactionCandidate.transaction))
            .where(
                TransactionCandidate.conversation_id == conversation.id,
                TransactionCandidate.status == "SELECTED",
            )
            .limit(1)
        )
        if selected is None or selected.transaction is None:
            raise DraftOperationError(
                "An explicit transaction selection is required before dispute explanation or drafting.",
                error_code="MISSING_SELECTED_TRANSACTION",
                status_code=409,
            )
        if selected.transaction.account_id != conversation.account_id:
            raise DraftOperationError(
                "Selected transaction is outside the authorized account scope.",
                error_code="ACCOUNT_SCOPE_VIOLATION",
                status_code=403,
            )
        return selected.transaction

    @staticmethod
    def get_active_draft(db: Session, conversation_id: int) -> DisputeDraft | None:
        """Return the latest non-superseded draft (or highest version) for a conversation."""
        active = db.scalar(
            select(DisputeDraft)
            .where(
                DisputeDraft.conversation_id == conversation_id,
                DisputeDraft.status.in_(_DRAFT_ACTIVE_STATUSES),
            )
            .order_by(DisputeDraft.draft_version.desc())
            .limit(1)
        )
        if active is not None:
            return active
        return db.scalar(
            select(DisputeDraft)
            .where(DisputeDraft.conversation_id == conversation_id)
            .order_by(DisputeDraft.draft_version.desc())
            .limit(1)
        )

    @classmethod
    def to_draft_response(
        cls,
        draft: DisputeDraft,
        *,
        session_reference: str,
        current_state: str,
        selected_tx: Transaction,
    ) -> DisputeDraftResponse:
        """Serialize a persisted DisputeDraft alongside its immutable transaction snapshot."""
        snapshot_raw = draft.transaction_snapshot or build_transaction_snapshot(selected_tx)
        snapshot = DraftTransactionSnapshot(
            transaction_reference=str(snapshot_raw["transaction_reference"]),
            merchant=str(snapshot_raw["merchant"]),
            amount=Decimal(str(snapshot_raw["amount"])),
            currency=str(snapshot_raw["currency"]),
            payment_method=str(snapshot_raw["payment_method"]),
            transaction_date=selected_tx.transaction_date,
            status=str(snapshot_raw["status"]),
            description=str(snapshot_raw["description"]),
        )
        return DisputeDraftResponse(
            draft_id=draft.id,
            draft_reference=draft.draft_reference,
            session_reference=session_reference,
            current_state=current_state,
            selected_transaction=snapshot,
            issue_category=draft.issue_category,
            customer_explanation=draft.explanation,
            structured_summary=draft.structured_summary,
            expected_outcome=draft.expected_outcome,
            actual_outcome=draft.actual_outcome,
            timeline_details=draft.timeline_details,
            merchant_contacted=draft.merchant_contacted,
            merchant_contact_details=draft.merchant_contact_details,
            refund_reversal_details=draft.refund_reversal_details,
            requested_resolution=draft.requested_resolution,
            missing_or_unknown_fields=list(draft.missing_or_unknown_fields or []),
            field_provenance=dict(draft.field_provenance or {}),
            draft_version=draft.draft_version,
            status=draft.status,
            content_hash=draft.content_hash,
            created_at=draft.created_at,
            updated_at=draft.updated_at,
        )

    @classmethod
    def merge_explanation_into_context(
        cls,
        db: Session,
        conversation: Conversation,
        message: Message,
        interpretation: ExplanationInterpretation,
    ) -> tuple[ConversationContext, dict[str, Any], list[str], list[str]]:
        """Merge interpreted customer explanation deterministically while preserving provenance."""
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
                explanation_state={},
                context_version=1,
            )
            db.add(context)
            db.flush()

        state = _default_explanation_state(context)
        provenance: dict[str, Any] = dict(state["provenance"])
        unknown_set: set[str] = set(state["unknown_fields"])
        active_conflicts: set[str] = {
            fname
            for fname, meta in provenance.items()
            if isinstance(meta, dict) and meta.get("status") == "CONFLICT"
        }

        now_iso = utc_now().isoformat()
        correction_cue = interpretation.is_correction or _has_explanation_correction_cue(
            message.content
        )
        rejected = set(interpretation.rejected_fields) | _extract_explanation_rejected_fields(
            message.content
        )
        cleared_this_turn: set[str] = set()

        # 1. Preserve verbatim customer notes strictly separate from AI summary.
        notes: list[dict[str, Any]] = list(state["raw_customer_notes"])
        if not any(item.get("message_id") == message.id for item in notes):
            notes.append({"message_id": message.id, "text": message.content})
        state["raw_customer_notes"] = notes

        if "customer_explanation" in rejected and interpretation.customer_explanation is None:
            prev_exp = state.get("customer_explanation")
            state["customer_explanation"] = None
            cleared_this_turn.add("customer_explanation")
            unknown_set.discard("customer_explanation")
            active_conflicts.discard("customer_explanation")
            provenance["customer_explanation"] = {
                "source": "CUSTOMER",
                "status": "CLEARED_BY_CUSTOMER",
                "message_id": message.id,
                "previous_value": prev_exp,
                "updated_at": now_iso,
            }
        elif correction_cue and (
            "explanation" in _norm_text(message.content)
            and interpretation.customer_explanation is not None
        ):
            prev_exp = state.get("customer_explanation")
            state["customer_explanation"] = interpretation.customer_explanation
            unknown_set.discard("customer_explanation")
            provenance["customer_explanation"] = {
                "source": "CUSTOMER",
                "status": "CORRECTED",
                "message_id": message.id,
                "previous_value": prev_exp,
                "updated_at": now_iso,
            }
        else:
            existing_exp = state.get("customer_explanation")
            addition = message.content.strip()
            if not existing_exp:
                state["customer_explanation"] = addition
                provenance["customer_explanation"] = {
                    "source": "CUSTOMER",
                    "status": "EXTRACTED",
                    "message_id": message.id,
                    "updated_at": now_iso,
                }
            elif addition not in existing_exp:
                combined = f"{existing_exp} {addition}".strip()
                state["customer_explanation"] = combined[:1500]
                provenance["customer_explanation"] = {
                    "source": "CUSTOMER",
                    "status": "APPENDED",
                    "message_id": message.id,
                    "updated_at": now_iso,
                }

        state["structured_summary"] = interpretation.structured_summary

        # 2. Merge issue_category cleanly.
        cat_prov_source = (provenance.get("issue_category") or {}).get("source")
        incoming_cat = interpretation.issue_category
        if incoming_cat != IssueCategory.UNKNOWN:
            if context.issue_category in (None, IssueCategory.UNKNOWN.value):
                context.issue_category = incoming_cat.value
                provenance["issue_category"] = {
                    "source": "AI_EXTRACTION",
                    "status": "EXTRACTED",
                    "message_id": message.id,
                    "updated_at": now_iso,
                }
            elif context.issue_category != incoming_cat.value:
                if correction_cue:
                    prev_cat = context.issue_category
                    context.issue_category = incoming_cat.value
                    provenance["issue_category"] = {
                        "source": "AI_EXTRACTION",
                        "status": "CORRECTED",
                        "message_id": message.id,
                        "previous_value": prev_cat,
                        "updated_at": now_iso,
                    }
                elif cat_prov_source == "CUSTOMER_CORRECTION":
                    # Preserve explicit customer PATCH category over stale non-correction AI classification.
                    pass
                elif conversation.current_state == ConversationState.EXPLANATION_COLLECTION.value:
                    # Only flag category conflict if customer introduces contradictory category mid-explanation.
                    prev_cat = context.issue_category
                    active_conflicts.add("issue_category")
                    provenance["issue_category"] = {
                        "source": "AI_EXTRACTION",
                        "status": "CONFLICT",
                        "message_id": message.id,
                        "candidate_values": [prev_cat, incoming_cat.value],
                        "updated_at": now_iso,
                    }
        elif "issue_category" in rejected and context.issue_category not in (None, IssueCategory.UNKNOWN.value):
            prev_cat = context.issue_category
            context.issue_category = None
            cleared_this_turn.add("issue_category")
            provenance["issue_category"] = {
                "source": "CUSTOMER",
                "status": "CLEARED_BY_CUSTOMER",
                "message_id": message.id,
                "previous_value": prev_cat,
                "updated_at": now_iso,
            }

        # 3. Handle explicit unknown fields without converting null into False.
        for unk in interpretation.unknown_fields:
            if unk in EDITABLE_DRAFT_FIELDS and state.get(unk) is None:
                unknown_set.add(unk)
                active_conflicts.discard(unk)
                provenance[unk] = {
                    "source": "CUSTOMER",
                    "status": "UNKNOWN_BY_CUSTOMER",
                    "message_id": message.id,
                    "updated_at": now_iso,
                }

        # 4. Merge boolean merchant_contacted strictly (null != False).
        inc_mc = interpretation.merchant_contacted
        ext_mc = state.get("merchant_contacted")
        if inc_mc is None:
            if "merchant_contacted" in rejected and (ext_mc is not None or "merchant_contacted" in active_conflicts):
                state["merchant_contacted"] = None
                active_conflicts.discard("merchant_contacted")
                cleared_this_turn.add("merchant_contacted")
                provenance["merchant_contacted"] = {
                    "source": "CUSTOMER",
                    "status": "CLEARED_BY_CUSTOMER",
                    "message_id": message.id,
                    "previous_value": ext_mc,
                    "updated_at": now_iso,
                }
        else:
            unknown_set.discard("merchant_contacted")
            if "merchant_contacted" in active_conflicts:
                if correction_cue:
                    state["merchant_contacted"] = inc_mc
                    active_conflicts.discard("merchant_contacted")
                    provenance["merchant_contacted"] = {
                        "source": "AI_EXTRACTION",
                        "status": "RESOLVED",
                        "message_id": message.id,
                        "updated_at": now_iso,
                    }
            elif ext_mc is None:
                state["merchant_contacted"] = inc_mc
                provenance["merchant_contacted"] = {
                    "source": "AI_EXTRACTION",
                    "status": "EXTRACTED",
                    "message_id": message.id,
                    "updated_at": now_iso,
                }
            elif ext_mc != inc_mc:
                if correction_cue:
                    state["merchant_contacted"] = inc_mc
                    provenance["merchant_contacted"] = {
                        "source": "AI_EXTRACTION",
                        "status": "CORRECTED",
                        "message_id": message.id,
                        "previous_value": ext_mc,
                        "updated_at": now_iso,
                    }
                else:
                    state["merchant_contacted"] = None
                    active_conflicts.add("merchant_contacted")
                    provenance["merchant_contacted"] = {
                        "source": "AI_EXTRACTION",
                        "status": "CONFLICT",
                        "message_id": message.id,
                        "candidate_values": [ext_mc, inc_mc],
                        "updated_at": now_iso,
                    }

        # 5. Merge text explanation fields cleanly.
        for fname in _TEXT_EXPLANATION_FIELDS:
            incoming_val = getattr(interpretation, fname)
            existing_val = state.get(fname)
            if incoming_val is None:
                if fname in rejected and (existing_val is not None or fname in active_conflicts):
                    state[fname] = None
                    active_conflicts.discard(fname)
                    cleared_this_turn.add(fname)
                    provenance[fname] = {
                        "source": "CUSTOMER",
                        "status": "CLEARED_BY_CUSTOMER",
                        "message_id": message.id,
                        "previous_value": existing_val,
                        "updated_at": now_iso,
                    }
                continue

            unknown_set.discard(fname)
            if fname in active_conflicts:
                cand_vals = provenance.get(fname, {}).get("candidate_values", [])
                if correction_cue or any(_norm_text(c) == _norm_text(incoming_val) for c in cand_vals):
                    state[fname] = incoming_val
                    active_conflicts.discard(fname)
                    provenance[fname] = {
                        "source": "AI_EXTRACTION",
                        "status": "RESOLVED",
                        "message_id": message.id,
                        "updated_at": now_iso,
                    }
                continue

            if existing_val is None:
                state[fname] = incoming_val
                provenance[fname] = {
                    "source": "AI_EXTRACTION",
                    "status": "EXTRACTED",
                    "message_id": message.id,
                    "updated_at": now_iso,
                }
            elif _norm_text(existing_val) == _norm_text(incoming_val):
                continue
            elif correction_cue:
                state[fname] = incoming_val
                provenance[fname] = {
                    "source": "AI_EXTRACTION",
                    "status": "CORRECTED",
                    "message_id": message.id,
                    "previous_value": existing_val,
                    "updated_at": now_iso,
                }
            elif (provenance.get(fname) or {}).get("source") == "CUSTOMER_CORRECTION":
                # Preserve explicit customer PATCH edit against non-correction AI paraphrases.
                if fname in _CONFLICT_TRACKED_TEXT_FIELDS:
                    state[fname] = None
                    active_conflicts.add(fname)
                    provenance[fname] = {
                        "source": "AI_EXTRACTION",
                        "status": "CONFLICT",
                        "message_id": message.id,
                        "candidate_values": [existing_val, incoming_val],
                        "updated_at": now_iso,
                    }
                continue
            elif fname in _CONFLICT_TRACKED_TEXT_FIELDS:
                state[fname] = None
                active_conflicts.add(fname)
                provenance[fname] = {
                    "source": "AI_EXTRACTION",
                    "status": "CONFLICT",
                    "message_id": message.id,
                    "candidate_values": [existing_val, incoming_val],
                    "updated_at": now_iso,
                }
            else:
                # Narrative text fields across turns may paraphrase earlier details; enrich
                # monotonically without raising false conflicts unless flagged as ambiguous/corrected.
                if _norm_text(existing_val) not in _norm_text(incoming_val):
                    combined = f"{existing_val} {incoming_val}".strip()
                    state[fname] = combined[:300]
                else:
                    state[fname] = incoming_val
                provenance[fname] = {
                    "source": "AI_EXTRACTION",
                    "status": "UPDATED",
                    "message_id": message.id,
                    "updated_at": now_iso,
                }

        # Handle category conflict resolution cleanly if incoming resolved active conflict with correction cue.
        if "issue_category" in active_conflicts and incoming_cat != IssueCategory.UNKNOWN:
            cand_vals = provenance.get("issue_category", {}).get("candidate_values", [])
            if correction_cue or incoming_cat.value in cand_vals:
                context.issue_category = incoming_cat.value
                active_conflicts.discard("issue_category")
                provenance["issue_category"] = {
                    "source": "AI_EXTRACTION",
                    "status": "RESOLVED",
                    "message_id": message.id,
                    "updated_at": now_iso,
                }

        # Update ambiguous fields from Gemini excluding already-resolved or unknown fields.
        ambig: list[str] = []
        for f in interpretation.ambiguous_information:
            if f not in unknown_set and (state.get(f) is None or f in active_conflicts):
                ambig.append(f)

        state["unknown_fields"] = sorted(unknown_set)
        state["ambiguous_fields"] = ambig
        state["provenance"] = provenance

        context.explanation_state = state
        context.latest_customer_message_id = message.id
        if not is_new:
            context.context_version += 1
        context.updated_at = utc_now()
        db.flush()

        EventService.record_event(
            db,
            conversation_id=conversation.id,
            event_type=EventType.EXPLANATION_COLLECTED,
            event_status=EventStatus.SUCCESS,
            input_summary=f"message_id={message.id}, context_version={context.context_version}",
            output_summary=(
                f"category={context.issue_category or 'UNKNOWN'}, "
                f"conflicts={len(active_conflicts)}, "
                f"unknown={len(unknown_set)}"
            ),
        )
        return context, state, sorted(active_conflicts), sorted(cleared_this_turn)

    @staticmethod
    def assess_explanation_completeness(
        context: ConversationContext,
        state: dict[str, Any],
        *,
        conflicts: list[str],
        cleared_this_turn: list[str],
    ) -> tuple[bool, list[str]]:
        """Determine strictly on the backend whether collected explanation supports a draft."""
        unknown_set = set(state.get("unknown_fields", []))
        missing: list[str] = []

        for cf in conflicts:
            if cf not in missing:
                missing.append(cf)
        for rf in cleared_this_turn:
            if rf not in missing:
                missing.append(rf)

        category = context.issue_category
        if category in (None, IssueCategory.UNKNOWN.value):
            if "issue_category" not in missing:
                missing.append("issue_category")

        explanation_text = (state.get("customer_explanation") or "").strip()
        if not explanation_text or len(explanation_text) < 6:
            if "customer_explanation" not in missing:
                missing.append("customer_explanation")

        if not state.get("actual_outcome") and "actual_outcome" not in unknown_set:
            if "actual_outcome" not in missing:
                missing.append("actual_outcome")

        # For UNAUTHORIZED_TRANSACTION, saying they never made/authorized the transaction
        # satisfies expected_outcome unless explicitly ambiguous or cleared.
        if (
            category != IssueCategory.UNAUTHORIZED_TRANSACTION.value
            and not state.get("expected_outcome")
            and "expected_outcome" not in unknown_set
        ):
            if "expected_outcome" not in missing:
                missing.append("expected_outcome")

        # Category-relevant ambiguity or refund promise check (optional if customer says unknown).
        if category == IssueCategory.REFUND_NOT_RECEIVED.value:
            has_refund_ctx = (
                state.get("refund_reversal_details") is not None
                or "refund_reversal_details" in unknown_set
            )
            if not has_refund_ctx and "refund_reversal_details" not in missing:
                missing.append("refund_reversal_details")

        for amb in state.get("ambiguous_fields", []):
            if amb not in unknown_set and amb not in missing:
                missing.append(amb)

        return (len(missing) == 0), missing

    @staticmethod
    def build_clarification_question(
        *,
        missing_fields: list[str],
        conflicts: list[str],
        state: dict[str, Any],
        interpretation: ExplanationInterpretation | None,
        last_assistant_content: str | None,
    ) -> str:
        """Select a safe, non-repetitive, single focused question controlled by the backend."""
        provenance = state.get("provenance", {})
        if conflicts:
            field = conflicts[0]
            label = field.replace("_", " ")
            candidates = provenance.get(field, {}).get("candidate_values", [])
            if len(candidates) >= 2:
                return (
                    f"Earlier you noted '{candidates[0]}' and later '{candidates[1]}' for "
                    f"the {label}. Could you clarify which one is accurate?"
                )
            return f"Could you clarify the {label} so I can prepare your dispute draft accurately?"

        asked_keys: list[str] = list(state.get("asked_clarification_keys", []))
        target_field = missing_fields[0] if missing_fields else "customer_explanation"

        if (
            interpretation is not None
            and interpretation.suggested_question
            and not detect_sensitive_data(interpretation.suggested_question).found
            and not detect_credential_solicitation(interpretation.suggested_question)
            and target_field not in asked_keys
            and (
                last_assistant_content is None
                or interpretation.suggested_question.strip() != last_assistant_content.strip()
            )
        ):
            return interpretation.suggested_question

        prompts = {
            "issue_category": (
                "Could you briefly describe what went wrong with this payment—for example, "
                "was it a duplicate charge, failed payment debit, missing refund, wrong amount, "
                "or an unauthorized transaction?"
            ),
            "customer_explanation": (
                "Could you describe in your own words what happened with this transaction?"
            ),
            "actual_outcome": (
                "What actually happened with the payment or order (for example, were you debited "
                "twice or did you not receive the goods/service)?"
            ),
            "expected_outcome": (
                "What did you expect to happen instead (or what should the final charge have been)?"
            ),
            "refund_reversal_details": (
                "Did the merchant confirm a cancellation or promise a refund or reversal, or have "
                "you contacted them about it?"
            ),
            "merchant_contacted": (
                "Have you contacted the merchant about this issue yet?"
            ),
        }
        candidate = prompts.get(
            target_field,
            f"Could you share a brief clarification regarding the {target_field.replace('_', ' ')}?",
        )
        if last_assistant_content is not None and candidate.strip() == last_assistant_content.strip():
            return (
                f"When you are ready, please clarify the {target_field.replace('_', ' ')} "
                "(or let me know if you are unsure) so we can complete your dispute draft."
            )
        return candidate

    @classmethod
    def prepare_or_update_draft(
        cls,
        db: Session,
        conversation: Conversation,
        *,
        selected_tx: Transaction,
        context: ConversationContext,
        state: dict[str, Any],
        is_complete: bool,
        missing_fields: list[str],
        event_type: EventType = EventType.DRAFT_PREPARED,
        expected_draft_id: int | None = None,
        expected_version: int | None = None,
        expected_content_hash: str | None = None,
    ) -> DisputeDraft:
        """Atomically supersede any prior active draft (with optional CAS check) and stage next version."""
        snapshot = build_transaction_snapshot(selected_tx)
        category = context.issue_category or IssueCategory.UNKNOWN.value
        explanation_text = (state.get("customer_explanation") or "").strip() or (
            " ".join(
                str(n.get("text", "")).strip()
                for n in state.get("raw_customer_notes", [])
                if n.get("text")
            )
        ).strip()

        unknown_fields = sorted(set(state.get("unknown_fields", [])))
        missing_or_unknown = sorted(set(missing_fields) | set(unknown_fields))
        provenance = dict(state.get("provenance", {}))
        content_hash = compute_draft_content_hash(
            transaction_snapshot=snapshot,
            issue_category=category,
            customer_explanation=explanation_text,
            structured_summary=state.get("structured_summary"),
            expected_outcome=state.get("expected_outcome"),
            actual_outcome=state.get("actual_outcome"),
            timeline_details=state.get("timeline_details"),
            merchant_contacted=state.get("merchant_contacted"),
            merchant_contact_details=state.get("merchant_contact_details"),
            refund_reversal_details=state.get("refund_reversal_details"),
            requested_resolution=state.get("requested_resolution"),
            missing_or_unknown_fields=missing_or_unknown,
        )

        # Supersede any currently active draft before inserting the incremented version.
        if expected_version is not None:
            cas_stmt = (
                update(DisputeDraft)
                .where(
                    DisputeDraft.conversation_id == conversation.id,
                    DisputeDraft.draft_version == expected_version,
                    DisputeDraft.status.in_(_DRAFT_ACTIVE_STATUSES),
                )
            )
            if expected_draft_id is not None:
                cas_stmt = cas_stmt.where(DisputeDraft.id == expected_draft_id)
            if expected_content_hash is not None:
                cas_stmt = cas_stmt.where(DisputeDraft.content_hash == expected_content_hash)
            cas_res = db.execute(
                cas_stmt.values(status=DraftStatus.SUPERSEDED.value, updated_at=utc_now())
            )
            if cas_res.rowcount == 0:
                db.rollback()
                latest_ver = db.scalar(
                    select(DisputeDraft.draft_version)
                    .where(
                        DisputeDraft.conversation_id == conversation.id,
                        DisputeDraft.status.in_(_DRAFT_ACTIVE_STATUSES),
                    )
                    .order_by(DisputeDraft.draft_version.desc())
                    .limit(1)
                )
                EventService.record_event(
                    db,
                    conversation_id=conversation.id,
                    event_type=EventType.VALIDATION_FAILED,
                    event_status=EventStatus.FAILED,
                    input_summary=f"expected_version={expected_version}",
                    output_summary=f"Rejected stale draft CAS update (current_version={latest_ver})",
                    error_code="STALE_DRAFT_VERSION",
                )
                db.commit()
                raise DraftVersionConflictError(
                    expected_version=expected_version,
                    current_version=latest_ver,
                )
        else:
            db.execute(
                update(DisputeDraft)
                .where(
                    DisputeDraft.conversation_id == conversation.id,
                    DisputeDraft.status.in_(_DRAFT_ACTIVE_STATUSES),
                )
                .values(status=DraftStatus.SUPERSEDED.value, updated_at=utc_now())
            )
        db.flush()

        max_ver = db.scalar(
            select(func.max(DisputeDraft.draft_version)).where(
                DisputeDraft.conversation_id == conversation.id
            )
        )
        next_version = (max_ver or 0) + 1
        draft_status = (
            DraftStatus.READY_FOR_REVIEW.value
            if is_complete
            else DraftStatus.INCOMPLETE.value
        )

        draft = DisputeDraft(
            conversation_id=conversation.id,
            transaction_id=selected_tx.id,
            draft_reference=f"dft_{secrets.token_hex(12)}",
            issue_category=category,
            explanation=explanation_text,
            structured_summary=state.get("structured_summary"),
            transaction_snapshot=snapshot,
            expected_outcome=state.get("expected_outcome"),
            actual_outcome=state.get("actual_outcome"),
            timeline_details=state.get("timeline_details"),
            merchant_contacted=state.get("merchant_contacted"),
            merchant_contact_details=state.get("merchant_contact_details"),
            refund_reversal_details=state.get("refund_reversal_details"),
            requested_resolution=state.get("requested_resolution"),
            missing_or_unknown_fields=missing_or_unknown,
            field_provenance=provenance,
            content_hash=content_hash,
            draft_version=next_version,
            status=draft_status,
        )
        db.add(draft)
        db.flush()

        # Draft mutations invalidate any prior pending confirmation bound to an older version/hash.
        inv_res = db.execute(
            update(DisputeConfirmation)
            .where(
                DisputeConfirmation.conversation_id == conversation.id,
                DisputeConfirmation.status == "PENDING",
            )
            .values(status="INVALIDATED", invalidated_at=utc_now())
        )
        if inv_res.rowcount > 0:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.CONFIRMATION_INVALIDATED,
                event_status=EventStatus.SUCCESS,
                input_summary=f"draft_ref={draft.draft_reference}, version={draft.draft_version}",
                output_summary="Invalidated pending confirmation because dispute draft changed",
            )

        EventService.record_event(
            db,
            conversation_id=conversation.id,
            event_type=event_type,
            event_status=EventStatus.SUCCESS,
            input_summary=f"draft_ref={draft.draft_reference}, version={draft.draft_version}",
            output_summary=(
                f"status={draft.status}, tx_ref={selected_tx.transaction_reference}, "
                f"category={category}"
            ),
        )
        return draft

    @staticmethod
    def format_draft_review_message(
        draft: DisputeDraft,
        selected_tx: Transaction,
        *,
        is_revision: bool = False,
    ) -> str:
        """Format a clear, customer-safe summary of the prepared or revised dispute draft."""
        heading = (
            f"I have updated your dispute draft (Version {draft.draft_version}):"
            if is_revision
            else f"I have prepared your dispute draft (Version {draft.draft_version}) for review:"
        )
        lines = [
            heading,
            (
                f"Selected transaction: {selected_tx.merchant} "
                f"({selected_tx.currency} {selected_tx.amount:.2f}, "
                f"ref {selected_tx.transaction_reference}, {selected_tx.payment_method})"
            ),
            f"Issue category: {draft.issue_category}",
            f"Your explanation: {draft.explanation}",
        ]
        if draft.expected_outcome:
            lines.append(f"Expected outcome: {draft.expected_outcome}")
        if draft.actual_outcome:
            lines.append(f"What happened: {draft.actual_outcome}")
        if draft.timeline_details:
            lines.append(f"Timeline: {draft.timeline_details}")
        if draft.merchant_contacted is not None:
            contacted_str = "Yes" if draft.merchant_contacted else "No"
            if draft.merchant_contact_details:
                contacted_str = f"{contacted_str} ({draft.merchant_contact_details})"
            lines.append(f"Merchant contacted: {contacted_str}")
        if draft.refund_reversal_details:
            lines.append(f"Refund/reversal status: {draft.refund_reversal_details}")
        if draft.requested_resolution:
            lines.append(f"Requested resolution: {draft.requested_resolution}")
        lines.append("Please review these details and let me know if any corrections are needed.")
        return " | ".join(lines)

    @classmethod
    def get_current_draft_response(
        cls,
        db: Session,
        conversation: Conversation,
    ) -> DisputeDraftResponse:
        """Retrieve the current structured dispute draft for an owned conversation."""
        selected_tx = cls.get_verified_selected_transaction(db, conversation)
        draft = cls.get_active_draft(db, conversation.id)
        if draft is None:
            raise DraftNotFoundError()
        return cls.to_draft_response(
            draft,
            session_reference=conversation.session_reference,
            current_state=conversation.current_state,
            selected_tx=selected_tx,
        )

    @classmethod
    def get_workflow_status(
        cls,
        db: Session,
        conversation: Conversation,
    ) -> ExplanationWorkflowStatusResponse:
        """Return read-only explanation progress and draft readiness for an owned session."""
        selected_candidate = db.scalar(
            select(TransactionCandidate)
            .options(joinedload(TransactionCandidate.transaction))
            .where(
                TransactionCandidate.conversation_id == conversation.id,
                TransactionCandidate.status == "SELECTED",
            )
            .limit(1)
        )
        tx_snapshot: DraftTransactionSnapshot | None = None
        if selected_candidate is not None and selected_candidate.transaction is not None:
            tx = selected_candidate.transaction
            if tx.account_id == conversation.account_id:
                tx_snapshot = DraftTransactionSnapshot(
                    transaction_reference=tx.transaction_reference,
                    merchant=tx.merchant,
                    amount=tx.amount,
                    currency=tx.currency,
                    payment_method=tx.payment_method,
                    transaction_date=tx.transaction_date,
                    status=tx.status,
                    description=tx.description,
                )

        context = db.scalar(
            select(ConversationContext).where(
                ConversationContext.conversation_id == conversation.id
            )
        )
        draft = cls.get_active_draft(db, conversation.id)

        if context is None:
            return ExplanationWorkflowStatusResponse(
                session_reference=conversation.session_reference,
                current_state=conversation.current_state,
                has_selected_transaction=tx_snapshot is not None,
                selected_transaction=tx_snapshot,
                is_draft_ready=False,
                active_draft_version=draft.draft_version if draft else None,
                active_draft_status=draft.status if draft else None,
            )

        state = _default_explanation_state(context)
        conflicts = [
            fname
            for fname, meta in state.get("provenance", {}).items()
            if isinstance(meta, dict) and meta.get("status") == "CONFLICT"
        ]
        is_ready, missing = cls.assess_explanation_completeness(
            context, state, conflicts=conflicts, cleared_this_turn=[]
        )
        return ExplanationWorkflowStatusResponse(
            session_reference=conversation.session_reference,
            current_state=conversation.current_state,
            has_selected_transaction=tx_snapshot is not None,
            selected_transaction=tx_snapshot,
            collected_explanation={
                "issue_category": context.issue_category,
                "customer_explanation": state.get("customer_explanation"),
                "structured_summary": state.get("structured_summary"),
                "expected_outcome": state.get("expected_outcome"),
                "actual_outcome": state.get("actual_outcome"),
                "timeline_details": state.get("timeline_details"),
                "merchant_contacted": state.get("merchant_contacted"),
                "merchant_contact_details": state.get("merchant_contact_details"),
                "refund_reversal_details": state.get("refund_reversal_details"),
                "requested_resolution": state.get("requested_resolution"),
            },
            missing_fields=missing,
            unknown_fields=list(state.get("unknown_fields", [])),
            field_provenance=dict(state.get("provenance", {})),
            is_draft_ready=is_ready and tx_snapshot is not None,
            active_draft_version=draft.draft_version if draft else None,
            active_draft_status=draft.status if draft else None,
        )

    @classmethod
    def apply_structured_correction(
        cls,
        db: Session,
        conversation: Conversation,
        payload: DraftCorrectionRequest,
    ) -> DraftCorrectionResponse:
        """Apply validated editable draft corrections atomically, versioning the draft."""
        if conversation.current_state in _TERMINAL_STATE_VALUES:
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary="draft_correction",
                output_summary=f"Rejected draft correction in terminal state '{conversation.current_state}'",
                error_code="CONVERSATION_TERMINAL_STATE",
            )
            db.commit()
            raise ConversationTerminalError(conversation.current_state)

        if conversation.current_state not in _DRAFT_CORRECTION_STATES:
            err = DraftOperationError(
                f"Draft correction is not permitted in state '{conversation.current_state}'.",
                error_code="INVALID_STATE_FOR_DRAFT_CORRECTION",
                status_code=409,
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

        selected_tx = cls.get_verified_selected_transaction(db, conversation)
        existing_draft = cls.get_active_draft(db, conversation.id)
        if existing_draft is None:
            raise DraftNotFoundError()

        if existing_draft.draft_version != payload.expected_version or (
            payload.expected_content_hash is not None
            and existing_draft.content_hash != payload.expected_content_hash
        ):
            EventService.record_event(
                db,
                conversation_id=conversation.id,
                event_type=EventType.VALIDATION_FAILED,
                event_status=EventStatus.FAILED,
                input_summary=f"expected_version={payload.expected_version}",
                output_summary=(
                    f"Rejected stale draft correction (current_version={existing_draft.draft_version})"
                ),
                error_code="STALE_DRAFT_VERSION",
            )
            db.commit()
            raise DraftVersionConflictError(
                expected_version=payload.expected_version,
                current_version=existing_draft.draft_version,
            )

        context = db.scalar(
            select(ConversationContext).where(
                ConversationContext.conversation_id == conversation.id
            )
        )
        if context is None:
            context = ConversationContext(
                conversation_id=conversation.id,
                issue_category=existing_draft.issue_category,
                fields_requiring_clarification=[],
                field_provenance={},
                explanation_state={},
                context_version=1,
            )
            db.add(context)
            db.flush()

        state = _default_explanation_state(context)
        if not state.get("customer_explanation") and existing_draft.explanation:
            state["customer_explanation"] = existing_draft.explanation
        provenance: dict[str, Any] = dict(state["provenance"])
        unknown_set: set[str] = set(state["unknown_fields"])
        now_iso = utc_now().isoformat()
        cleared_fields: list[str] = []

        # Ensure sensitive credentials cannot enter even indirectly (e.g., direct service call).
        for fname in EDITABLE_DRAFT_FIELDS:
            val = getattr(payload, fname)
            if isinstance(val, str) and detect_sensitive_data(val).found:
                EventService.record_event(
                    db,
                    conversation_id=conversation.id,
                    event_type=EventType.VALIDATION_FAILED,
                    event_status=EventStatus.FAILED,
                    input_summary="draft_correction",
                    output_summary="Rejected sensitive credentials in draft correction",
                    error_code="SENSITIVE_DATA_REJECTED",
                )
                db.commit()
                raise MessageValidationError(
                    "Draft correction contains sensitive credentials and cannot be saved.",
                    error_code="SENSITIVE_DATA_REJECTED",
                )

        try:
            for field_to_clear in payload.clear_fields:
                if field_to_clear == "issue_category":
                    prev_val: Any = context.issue_category
                    context.issue_category = None
                else:
                    prev_val = state.get(field_to_clear)
                    state[field_to_clear] = None
                unknown_set.discard(field_to_clear)
                if prev_val is not None:
                    cleared_fields.append(field_to_clear)
                provenance[field_to_clear] = {
                    "source": "CUSTOMER_CORRECTION",
                    "status": "CLEARED_BY_CUSTOMER",
                    "previous_value": prev_val,
                    "updated_at": now_iso,
                }

            for field_unknown in payload.mark_unknown_fields:
                prev_val = state.get(field_unknown)
                state[field_unknown] = None
                unknown_set.add(field_unknown)
                provenance[field_unknown] = {
                    "source": "CUSTOMER_CORRECTION",
                    "status": "UNKNOWN_BY_CUSTOMER",
                    "previous_value": prev_val,
                    "updated_at": now_iso,
                }

            if payload.issue_category is not None:
                prev_cat = context.issue_category
                context.issue_category = payload.issue_category.value
                if "issue_category" in cleared_fields:
                    cleared_fields.remove("issue_category")
                provenance["issue_category"] = {
                    "source": "CUSTOMER_CORRECTION",
                    "status": "CORRECTED",
                    "previous_value": prev_cat,
                    "updated_at": now_iso,
                }

            for fname in EDITABLE_DRAFT_FIELDS - {"issue_category"}:
                new_val = getattr(payload, fname)
                if new_val is None:
                    continue
                prev_val = state.get(fname)
                state[fname] = new_val
                unknown_set.discard(fname)
                if fname in cleared_fields:
                    cleared_fields.remove(fname)
                provenance[fname] = {
                    "source": "CUSTOMER_CORRECTION",
                    "status": "CORRECTED",
                    "previous_value": prev_val,
                    "updated_at": now_iso,
                }

            state["unknown_fields"] = sorted(unknown_set)
            state["provenance"] = provenance

            conflicts = [
                fname
                for fname, meta in provenance.items()
                if isinstance(meta, dict) and meta.get("status") == "CONFLICT"
            ]
            is_complete, missing = cls.assess_explanation_completeness(
                context, state, conflicts=conflicts, cleared_this_turn=cleared_fields
            )

            snapshot = build_transaction_snapshot(selected_tx)
            candidate_missing_or_unknown = sorted(set(missing) | unknown_set)
            candidate_hash = compute_draft_content_hash(
                transaction_snapshot=snapshot,
                issue_category=context.issue_category or IssueCategory.UNKNOWN.value,
                customer_explanation=(state.get("customer_explanation") or "").strip(),
                structured_summary=state.get("structured_summary"),
                expected_outcome=state.get("expected_outcome"),
                actual_outcome=state.get("actual_outcome"),
                timeline_details=state.get("timeline_details"),
                merchant_contacted=state.get("merchant_contacted"),
                merchant_contact_details=state.get("merchant_contact_details"),
                refund_reversal_details=state.get("refund_reversal_details"),
                requested_resolution=state.get("requested_resolution"),
                missing_or_unknown_fields=candidate_missing_or_unknown,
            )
            candidate_status = (
                DraftStatus.READY_FOR_REVIEW.value
                if is_complete
                else DraftStatus.INCOMPLETE.value
            )

            # Avoid creating duplicate/unnecessary versions on true no-op PATCH corrections.
            if (
                candidate_hash == existing_draft.content_hash
                and candidate_status == existing_draft.status
                and not cleared_fields
            ):
                db.rollback()
                db.refresh(existing_draft)
                return DraftCorrectionResponse(
                    session_reference=conversation.session_reference,
                    current_state=conversation.current_state,
                    draft=cls.to_draft_response(
                        existing_draft,
                        session_reference=conversation.session_reference,
                        current_state=conversation.current_state,
                        selected_tx=selected_tx,
                    ),
                    assistant_message=(
                        f"No material changes were detected; draft remains at Version "
                        f"{existing_draft.draft_version}."
                    ),
                    is_complete=is_complete,
                    version_created=False,
                    missing_fields=missing,
                )

            # Run CAS supersede/insert FIRST (without prior db.flush() holding SQLite write lock)
            # so racing concurrent PATCH requests serialize atomically on the draft CAS UPDATE.
            new_draft = cls.prepare_or_update_draft(
                db,
                conversation,
                selected_tx=selected_tx,
                context=context,
                state=state,
                is_complete=is_complete,
                missing_fields=missing,
                event_type=EventType.DRAFT_CORRECTED,
                expected_draft_id=existing_draft.id,
                expected_version=payload.expected_version,
                expected_content_hash=payload.expected_content_hash,
            )

            context.explanation_state = state
            context.context_version += 1
            context.updated_at = utc_now()
            db.flush()

            if is_complete:
                if conversation.current_state in {
                    ConversationState.EXPLANATION_COLLECTION.value,
                    ConversationState.CONFIRMATION.value,
                }:
                    ConversationStateMachine.transition(
                        db,
                        conversation,
                        ConversationState.DRAFT_REVIEW,
                        reason=f"Revised draft v{new_draft.draft_version} ready for customer review",
                    )
                reply_text = cls.format_draft_review_message(
                    new_draft, selected_tx, is_revision=True
                )
            else:
                if conversation.current_state == ConversationState.CONFIRMATION.value:
                    ConversationStateMachine.transition(
                        db,
                        conversation,
                        ConversationState.DRAFT_REVIEW,
                        reason=f"Draft v{new_draft.draft_version} changed; invalidated pending confirmation",
                    )
                if conversation.current_state == ConversationState.DRAFT_REVIEW.value:
                    ConversationStateMachine.transition(
                        db,
                        conversation,
                        ConversationState.EXPLANATION_COLLECTION,
                        reason=(
                            f"Draft v{new_draft.draft_version} became incomplete after correction; "
                            "collecting missing details"
                        ),
                    )
                reply_text = cls.build_clarification_question(
                    missing_fields=missing,
                    conflicts=conflicts,
                    state=state,
                    interpretation=None,
                    last_assistant_content=None,
                )
                EventService.record_event(
                    db,
                    conversation_id=conversation.id,
                    event_type=EventType.CLARIFICATION_REQUESTED,
                    event_status=EventStatus.SUCCESS,
                    input_summary=f"draft_version={new_draft.draft_version}",
                    output_summary=f"missing={','.join(missing)}",
                )

            MessageService.add_assistant_message(
                db,
                conversation,
                content=reply_text,
                commit=False,
            )
            db.commit()
            db.refresh(new_draft)
            return DraftCorrectionResponse(
                session_reference=conversation.session_reference,
                current_state=conversation.current_state,
                draft=cls.to_draft_response(
                    new_draft,
                    session_reference=conversation.session_reference,
                    current_state=conversation.current_state,
                    selected_tx=selected_tx,
                ),
                assistant_message=reply_text,
                is_complete=is_complete,
                missing_fields=missing,
            )
        except DisputeLineError:
            db.rollback()
            raise
        except SQLAlchemyError as exc:
            db.rollback()
            raise DisputeLineError(
                code="DRAFT_CORRECTION_FAILED",
                message="Unable to save draft correction due to a storage error.",
                status_code=500,
            ) from exc
