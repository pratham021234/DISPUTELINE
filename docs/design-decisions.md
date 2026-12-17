# DisputeLine Design Decisions

This document records the core architectural decisions, constraints, and trade-offs made at project initialization.

---

## DD-01: Backend-Owned State Machine vs. Autonomous LLM Agent Loop

- **Decision:** The FastAPI backend owns the deterministic workflow state machine, validation, database queries, draft versioning, confirmation checks, and case creation. Gemini is invoked strictly as a structured language interpreter and response suggester.
- **Rationale:** Banking dispute intake requires strict invariants (account scoping, candidate verification, explicit confirmation on exact draft version, idempotent case creation). An autonomous LLM tool loop risks skipping steps, hallucinating transaction IDs, or creating duplicate cases.
- **Trade-off:** Slightly more explicit orchestration code in Python, in exchange for deterministic testability, auditability, and zero reliance on prompt compliance for business rules.

---

## DD-02: Strict Pydantic-Validated Structured Outputs from Gemini

- **Decision:** All Gemini responses must conform to versioned Pydantic schemas (e.g., extracted merchant/amount/date hints, issue classification, missing fields, suggested customer reply, handoff signal). Invalid or unparseable model responses are logged in `model_calls` and `workflow_events` and handled via safe fallback/retry/handoff rather than crashing or mutating state.
- **Rationale:** Decouples natural-language understanding from business logic and prevents malformed outputs from corrupting workflow state.
- **Observability Rule:** Only observable inputs, validated outputs, latency, status, and errors are persisted and shown. Hidden model chain-of-thought is never requested, stored, or displayed.

---

## DD-03: Candidate-Scoped Transaction Search & Verification

- **Decision:** Transaction search runs exclusively against `synthetic_transactions` filtered by the conversation's authorized `account_id`. Approximate matching supports merchant fuzzy similarity, amount tolerance, and date windowing, persisting returned rows into `transaction_candidates`.
- **Verification Rule:** When the customer selects a transaction, the backend verifies that the submitted `transaction_id` exists in `transaction_candidates` for that `conversation_id`.
- **Important Invariant:** A high match score only indicates search relevance to what the customer described; it is **never** treated as evidence of fraud or authorization validity.

---

## DD-04: Draft Versioning & Confirmation Binding

- **Decision:** Every dispute draft stores an incrementing `version` and a deterministic `content_hash` over its material fields (`transaction_id`, `issue_category`, `disputed_amount`, `explanation`).
- **Invalidation Rule:** Confirmation payloads must explicitly reference `(draft_id, draft_version, content_hash)`. Any material edit creates a new draft version, marks any earlier confirmation as invalidated (`confirmation_invalidated` event), and requires fresh explicit confirmation before case creation.
- **Idempotency Rule:** `dispute_cases` enforces a unique `idempotency_key` (derived from `conversation_id` + `draft_id` + `draft_version` or client-provided idempotency token bound to the confirmed draft) so retries or double-clicks never create duplicate cases.

---

## DD-05: Browser Web Speech API (Push-to-Talk) + Text Fallback

- **Decision:** Voice input uses browser `SpeechRecognition` (push-to-talk) and spoken output uses `SpeechSynthesis`, backed by an always-available text input and transcript view.
- **Rationale:** Meets the locked stack with zero extra audio streaming infrastructure while keeping the voice UX explicit and predictable.
- **Trade-off:** Browser compatibility varies (Chromium-based browsers generally support `SpeechRecognition`; Firefox/some environments may not). Unsupported browsers and microphone permission/capture errors must be surfaced clearly without blocking the dispute workflow.

---

## DD-06: SQLite + SQLAlchemy for Initial Persistence

- **Decision:** Use SQLite via SQLAlchemy ORM with explicit session management and schema initialization/migrations.
- **Rationale:** Zero external database setup on Windows, deterministic Pytest execution with isolated temporary DBs, and clean separation so a future migration to PostgreSQL requires minimal changes.
- **Trade-off:** SQLite write concurrency is limited compared to PostgreSQL; acceptable for single-node local/demo concurrency with WAL mode if needed.

---

## DD-07: Single Monorepo with Separate `frontend/` and `backend/`

- **Decision:** Keep React/Vite/TypeScript in `frontend/` and Python/FastAPI in `backend/` inside `disputeline-ai`, communicating over typed JSON REST APIs.
- **Rationale:** Enforces clean separation of concerns, independent test suites (`pytest` vs. frontend tests/typecheck), and ensures API keys and business rules cannot leak into client code.

---

## DD-08: Real Persisted Data Only in the Operations Console

- **Decision:** Every metric, timeline, failure count, handoff queue, and evaluation result in the Operations Console is computed from SQLite tables (`agent_events` / observability tables, `dispute_cases`, etc.).
- **Rationale:** Zero fabricated KPIs or mock logs; if no conversations or failures have occurred yet, the console accurately shows empty/zero states.

---

## DD-09: Demo Session References vs. Production Authentication (Milestone 2)

- **Decision:** Conversations use server-generated unpredictable `session_reference` tokens (`sess_` + 24 bytes URL-safe randomness) bound server-side to synthetic account `DEMO-ACCT-001`. Endpoints never accept a client-supplied `account_id` and always scope queries by `(session_reference, account_id)`.
- **Limitation:** `session_reference` is an opaque session identifier for the simulation, **not** a production authentication or authorization system (no user login, OAuth, or fake JWT layer).

---

## DD-10: Public Role Enforcement & Audit Persistence on Validation Failures (Milestone 2)

- **Decision:** `MessageService` validates `role == "customer"`, non-empty trimmed content, null-byte absence, and maximum length (`2000` chars) inside the service layer rather than relying solely on Pydantic request rejection, and commits a `VALIDATION_FAILED` `AgentEvent` before raising `MessageValidationError` (`422`) or `ConversationTerminalError` (`409`).
- **Rationale:** Ensures customers cannot impersonate `assistant` or `system` messages while keeping rejected validation attempts observable in `agent_events` without fabricating AI replies.

---

## DD-11: Pre-Persistence Credential Rejection & Pattern Limitations (Milestone 2.1)

- **Decision:** `MessageService.validate_and_normalize` runs `detect_sensitive_data` before persisting any `Message`, rejecting messages with identifiable OTPs, UPI/ATM PINs, CVVs, explicit password assignments, or 13–19 digit card numbers (`422 SENSITIVE_DATA_REJECTED`) and recording only the detected category names in `VALIDATION_FAILED`. `RequestValidationError` and unhandled exception handlers also omit raw request inputs, SQL statements, and tracebacks.
- **Trade-off & Limitation:** Precision regex rules avoid false positives on ordinary dispute statements (e.g., *"I never received an OTP"* or *"card ending in 4321"*), but pattern-based detection cannot guarantee catching every obfuscated, spelled-out, or multi-turn secret; it is a defense-in-depth guardrail rather than complete DLP.

---

## DD-12: Persisting Selection via `transaction_candidates` Without Altering `conversations` (Milestone 3)

- **Decision:** Persist offered search batches and customer selections in a dedicated `transaction_candidates` table (`CANDIDATE` / `SELECTED` / `NOT_SELECTED`) enforced by a SQLite partial unique index (`status = 'SELECTED'` per `conversation_id`) rather than adding a `selected_transaction_id` column to `conversations`.
- **Rationale:** Keeps the existing `conversations` table schema 100% backward-compatible with `Base.metadata.create_all` on existing SQLite databases without requiring `ALTER TABLE` or database resets, while guaranteeing batch-scoped candidate verification.

---

## DD-13: Payment Method Conflict as Ranking Penalty & Empty Search Return to `ISSUE_COLLECTION` (Milestone 3)

- **Decision:** Conflicting `payment_method` (e.g., searching `CARD` for a `UPI` transaction) applies a `-15.00` score penalty with an explicit mismatch reason rather than hard-excluding strong merchant+amount matches (while `payment_method`-only searches still exclude conflicting methods). Empty searches transition `ISSUE_COLLECTION -> TRANSACTION_SEARCH -> ISSUE_COLLECTION` and emit `TRANSACTION_SEARCH_EMPTY`.
- **Rationale:** Customers occasionally misremember whether a charge used UPI or card; surfacing strong merchant/amount matches with a transparent penalty reason aids recovery, and returning to `ISSUE_COLLECTION` keeps the conversation immediately re-searchable.

---

## DD-14: Audit Refinements to Date Filtering, Small-Amount Tolerances & Short-Token Substrings (Milestone 3.1)

- **Decision:** Keep `TRANSACTION_MIN_MATCH_SCORE = 40.00` and `SQL_PREFILTER_LIMIT = 200`, while fixing three defects discovered during the Milestone 3.1 audit:
  1. Convert `criteria.transaction_date` (`date`) to UTC `datetime` bounds in `_fetch_scoped_transactions` before comparing against `UTCDateTime` (preventing `AttributeError` on date-only and amount+date searches).
  2. Tighten approximate amount tolerance floors from `max(25.00, 5%)` / `max(100.00, 15%)` to `max(5.00, 5%)` / `max(15.00, 15%)` so small-amount searches (e.g., `50.00`) do not over-match unrelated charges.
  3. Require `len(query) >= 3` for substring merchant matching (using exact/token matching for 1–2 char inputs) to prevent 1–2 character noise from matching unrelated merchants.
- **Rationale:** Preserves partial-criteria normalization accuracy without loosening the 200-row memory bound; scores remain strictly deterministic rankings and never imply fraud or definitive transaction identity.

---

## DD-15: Search Signal Sufficiency Gate & Supporting-Only Confidence Ceiling (Milestone 3.2)

- **Decision:** Separate **signal sufficiency** (`assess_search_signal_sufficiency`), **match score** (`score_transaction`), and **candidate threshold** (`TRANSACTION_MIN_MATCH_SCORE = 40.00`):
  - `payment_method` is strictly a supporting criterion; `payment_method`-only requests fail with `422 INSUFFICIENT_SEARCH_CRITERIA`.
  - Generic `description`-only or `description + payment_method` inputs lacking distinctive non-generic terms (`len >= 4`, outside common banking words) also fail with `422 INSUFFICIENT_SEARCH_CRITERIA`.
  - Specific `description`-only searches normalize against a `10.00` denominator floor (capped at `50.00`, or `60.00` with `payment_method` against `25.00`) so supporting-only matches never report `100.00` confidence.
  - `merchant`-only, `amount`-only, and `transaction_date`-only searches remain enabled and bounded.
- **Rationale:** Normalization over supplied weights is mathematically consistent, but normalization alone cannot distinguish identifying attributes from broad/generic filters; separating signal sufficiency prevents broad candidate dumps without distorting score thresholds.

---

## DD-16: Isolated Non-Mutating Interpretation Endpoint & `SecretStr` Key Handling (Milestone 4)

- **Decision:** Expose `POST /api/v1/conversations/{session_reference}/interpret` operating on an existing persisted customer `message_id`, returning `ConversationInterpretation` without mutating `conversations.current_state`, creating messages, or triggering transaction search. Store `GEMINI_API_KEY` as `pydantic.SecretStr | None` (never required at startup) and inject `GeminiClientProtocol` via FastAPI dependency injection.
- **Rationale:** Decouples natural-language interpretation from deterministic workflow orchestration, keeps backend startup functional without external API keys, prevents key exposure in logs/reprs, and allows deterministic offline Pytest verification with zero external API calls.

---

## DD-17: JSON Envelope Prompt Isolation & Qualitative Confidence Semantics (Milestone 4.1)

- **Decision:** Replace raw `<untrusted_customer_message>` XML delimiters with a JSON-serialized envelope (`{"conversation_context": ..., "untrusted_customer_message": ...}`) after NFKC + zero-width character normalization and `\u003c`/`\u003e` escaping, expand credential-solicitation & `AIza...` secret checks in `sensitive_data.py`, and explicitly document `field_confidence` / `overall_confidence` as non-calibrated qualitative language-extraction indicators.
- **Rationale:** Raw XML delimiters can be broken by a literal `</untrusted_customer_message>` inside untrusted customer text; JSON string escaping eliminates delimiter breakout while backend state ownership and Pydantic validation remain the hard enforcement boundary (since no prompt framing alone guarantees 100% immunity against adversarial LLM behavior).
- **Alternative Considered for Confidence:** Replacing numeric `0.0–1.0` model self-reports with discrete qualitative bands (`HIGH`/`MEDIUM`/`LOW`) or omitting confidence entirely from automated decisions. Keeping bounded `[0.0, 1.0]` indicators strictly informational (never used to trigger searches, transitions, or cases, and paired with `CONFIDENCE_NOTE`) satisfies schema visibility without misusing uncalibrated scores for control flow.

---

## DD-18: Out-of-Transaction Gemini Calls, Bounded Leases & Fencing (`message_process_records`) (Milestone 5 / Audited 5.1)

- **Decision:** Split `ConversationOrchestrationService.process_customer_message` into three phases: (1) short atomic lease claim on `message_process_records` (`UNIQUE(message_id)`, status `PROCESSING`, cryptographic `lease_token`, `processing_started_at`, `lease_expires_at`, `attempt_count`), (2) Gemini interpretation outside any open DB write transaction, and (3) strict expiry + token-fenced CAS finalization (`WHERE id = :id AND status = 'PROCESSING' AND lease_token = :claimed_token AND lease_expires_at > :now`) committing context merge (`conversation_contexts`), deterministic search (`TransactionSearchService(..., commit=False)`), internal assistant message (`MessageService.add_assistant_message`), and `MessageProcessRecord(status='COMPLETED', response_payload=...)`.
- **Rationale & Recovery Policy:** Prevents SQLite write locks during external Gemini latency and prevents abandoned `PROCESSING` locks after worker crashes/timeouts from deadlocking a message forever. Expired leases are reclaimed atomically via compare-and-set on the previous `lease_token`, and requiring both matching `lease_token` and `lease_expires_at > now` on finalization and failure-marking guarantees an expired worker cannot commit after its ownership has elapsed (even before another worker reclaims the record) or overwrite a newer attempt (`409 ORCHESTRATION_LEASE_EXPIRED`). Note that fencing prevents stale database commits, whereas an already-running external Gemini HTTP request continues until its SDK timeout completes. Single-node SQLite single-writer locks serialize concurrent CAS updates cleanly without distributed lock infrastructure; limitations include host UTC clock assumptions on `lease_expires_at` and conservative `ORCHESTRATION_LEASE_SECONDS = 30.0` headroom above `GEMINI_TIMEOUT_SECONDS = 15.0`.

---

## DD-19: Explicit Correction Cues, Field Invalidation & Conflict Clarification (Milestone 5 / Audited 5.1)

- **Decision:** Non-null extracted values fill missing context fields, `null` never overwrites existing values except for explicit field-rejection cues (`"No, that amount is incorrect"` -> `CLEARED_BY_CUSTOMER` requesting replacement), explicit correction/contrast phrasing (`actually`, `I meant`, `sorry`, `correction`, `not my card`, `no, it was`, etc.) updates the field with `CORRECTED` provenance, and unclarified conflicting values clear the active value and flag `CONFLICT` with `candidate_values` for customer disambiguation.
- **Rationale & Limitations:** Prevents silent loss of multi-turn context and avoids silently guessing on ambiguous alternatives while letting customers retract or contrast incorrect values cleanly. Pattern-based cue detection is inherently heuristic: if a customer uses subtle idiomatic corrections outside known cue patterns, the system conservatively falls back to `CONFLICT` disambiguation rather than silently overwriting known context.

---

## DD-20: Append-Only Draft Versioning, Optimistic `PATCH` CAS & Active-Draft Index (Milestone 6 / Audited 6.1)

- **Decision:** Store ongoing explanation state inside `ConversationContext.explanation_state` while in `EXPLANATION_COLLECTION`; only create `DisputeDraft` rows once backend completeness passes (or when a correction in `DRAFT_REVIEW` requires recording an `INCOMPLETE` revision). Enforce `UniqueConstraint(conversation_id, draft_version)` and SQLite partial unique index `uq_dispute_drafts_one_active_per_conv` (`WHERE status IN ('DRAFT', 'READY_FOR_REVIEW', 'INCOMPLETE')`), superseding prior drafts atomically before inserting the next version with a recalculated SHA-256 `content_hash`. Direct `PATCH /draft` requests require `expected_version` (plus optional `expected_content_hash`), run atomic CAS `UPDATE` on `dispute_drafts` ahead of `ConversationContext` flushes (`409 STALE_DRAFT_VERSION` on mismatch), and skip redundant versioning (`version_created=false`) on true no-op edits. `ConversationOrchestrationService` calls `db.expire_all()` post-Gemini so concurrent `PATCH` commits are observed reliably and `CUSTOMER_CORRECTION` provenance is protected from non-correction AI overwrite.
- **Rationale & Known Limitations:** Prevents lost updates under concurrent `PATCH` or `/process` + `PATCH` races (where SQLite write locks alone cannot prevent application-level stale reads under `expire_on_commit=False`). Note that repeated identical `PATCH` retries after a successful v1 -> v2 commit intentionally return `409 STALE_DRAFT_VERSION` (`expected_version=1` no longer matches `current_version=2`) rather than blindly re-applying over newer edits, whereas retrying after a rolled-back server error with `expected_version=1` succeeds cleanly. Separating `PATCH` optimistic CAS from `/process` `MessageProcessRecord` leases avoids coupling non-AI synchronous REST edits to Gemini lease lifetimes. Separating discrete conflict-tracked fields (`issue_category`, `merchant_contacted`, `requested_resolution`) from monotonically enriched narrative fields prevents false `CONFLICT` loops when Gemini rephrases prose across turns, though subtle semantic contradictions in free-text prose rely on `is_correction` / `ambiguous_information` cues.

---

## DD-21: Hashed Opaque Confirmation References, Atomic CAS & Simulated Case Constraints (Milestone 7)

- **Decision:** Introduce `DisputeConfirmation` storing only SHA-256 `reference_hash` of 128-bit `conf_<hex>` references (returned once on `POST .../confirmation`), bound strictly to `(conversation_id, draft_id, draft_version, draft_content_hash, transaction_id, expires_at)`. Enforce SQLite partial unique indexes `uq_dispute_confirmations_one_pending_per_conv` (`status='PENDING'`) and `uq_dispute_confirmations_one_confirmed_per_conv` (`status='CONFIRMED'`), plus `uq_dispute_cases_one_per_conversation` and `uq_dispute_cases_confirmation_id` on `dispute_cases`. Material draft edits atomically invalidate any `PENDING` confirmation inside the same transaction. Case creation consumes `PENDING -> CONFIRMED` via SQL CAS (`expires_at > now`) and commits the simulated `DisputeCase` (`status='SUBMITTED'`, `is_simulated=true`), `dispute_case_id` link, `COMPLETED` state transition, events, and assistant completion message atomically.
- **Rationale & Known Limitations:** Eliminates plaintext token exposure at rest and in audit logs, prevents TOCTOU submission of stale drafts or expired/cancelled confirmations, makes replays of successful confirmation idempotent (returning the exact single created case), and ensures chat messages like `"yes"` through Gemini `/process` can never bypass explicit confirmation. Requires the caller/UI to retain the `confirmation_reference` issued on intent creation (re-requesting intent cleanly rotates the pending confirmation with a new token).

---

## DD-22: Fail-Closed Read-Only Operations Boundary & Sanitized Observability (Milestone 8 / Audited 8.1)

- **Decision:** Protect all `/api/v1/ops/*` HTTP `GET` routes with router-level `require_ops_auth` (`HTTPBearer(auto_error=False)` + constant-time SHA-256 `hmac.compare_digest` against `OPS_API_KEY: SecretStr | None`). Unconfigured `OPS_API_KEY` fails closed with `503 OPS_NOT_CONFIGURED`; missing, malformed, or incorrect tokens return a uniform `401 OPS_UNAUTHORIZED` without credential hints. Implement `OpsService` with SQL `GROUP BY` aggregations distinguishing event totals, unique processing attempts (`SUM(attempt_count)` / `failed_processing_attempts`), unique affected conversations (`unique_conversations_with_failures`), and current outstanding work (`nonterminal_conversations`, `pending_confirmations`, `active_processing_records`, `unresolved_failed_processing_records`). Bound conversation detail collections (`message_limit`/`event_limit`, child caps `200`), omit `reference_hash`, `confirmed_content_hash`, `draft_content_hash`, `content_hash`, `lease_token`, `response_payload`, secrets, and `account_id`, and apply recursive Unicode/punctuation credential, DB URI, Bearer, and traceback scrubbing.
- **Rationale & Known Limitations:** Prevents unauthenticated ops access and `403` discrepancies on malformed headers, eliminates internal digest exposure and nested JSON/Unicode secret leaks, prevents unbounded detail memory growth without introducing N+1 queries, and avoids conflating historical retry failures with unresolved failures. Remaining limitations: pattern-based scrubbing cannot guarantee catching every arbitrary unformatted string or semantic leak; single shared `OPS_API_KEY` is a development-stage gate rather than enterprise IAM/SSO/RBAC; and `conversation_detail` caps child collections (`candidates`, `drafts`, `confirmations`, `processing_records`) at `200` (sufficient for single-dispute sessions, though long event/message histories use `message_offset`/`event_offset` or `/events`).

---

## DD-23: In-Memory Operations Frontend Session & Separate Protected Routes (Milestone 9)

- **Decision:** Build the Operations Console frontend (`frontend/`) with React 19, TypeScript, Vite, React Router, Tailwind CSS, Lucide icons, and Vitest, keeping `OPS_API_KEY` strictly in React `useState` memory (`OpsAuthContext`), validating credentials against `GET /api/v1/ops/dashboard` before entering protected `/ops/*` routes, separating `/` (`CustomerPortalPlaceholderPage`) from `/ops/*`, and rendering `OpsDashboardPage` strictly from real Milestone 8 backend metrics (showing skeleton loaders while fetching, alert panels on `401`/`503`/network/malformed errors without fake zeros, and clearly labelled coming-soon views for Cases, Conversations, Agent Activity, and Processing & Failures).
- **Rationale & Known Limitations:** Prevents credential exfiltration via browser storage (`localStorage`/`sessionStorage`/`IndexedDB`/cookies) or Vite build-time env exposure (`VITE_*`), guarantees the backend validates every request, and prevents misleading hardcoded or stale metrics. Limitations: reloading the browser tab intentionally clears the in-memory session and requires re-entering `OPS_API_KEY`; shared-key auth does not provide multi-user roles or SSO; and detailed ops inspection tables/customer portal voice UI remain for subsequent milestones.

---

## Open Decisions to Confirm Before Relevant Milestones

1. **Multi-Account Demo Persona Switching (Future Milestone):** Currently all conversations are scoped strictly to `DEMO-ACCT-001`. If multi-persona switching is added later, account binding will remain server-side via session creation rules rather than trusting arbitrary client `account_id` values.
2. **Approximate Matching Thresholds (Milestone 3+):** Default tolerances (e.g., amount tolerance ±5% or ±2.00, date window ±5 days) will be configurable in backend settings and surfaced read-only in Operations Console Settings.
