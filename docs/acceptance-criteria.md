# DisputeLine Acceptance Criteria

A milestone or final release is only complete when every relevant criterion below is verified through executed tests or directly observed end-to-end behavior.

---

## 1. Customer Intake & Dispute Workflow

- [ ] Customer can start a new dispute conversation with a clear **Demo / Simulation Mode** indicator visible at all times.
- [ ] Customer can submit messages via push-to-talk voice (`SpeechRecognition`) or text input.
- [ ] Spoken agent responses (`SpeechSynthesis`) can be played, paused/stopped, or muted without breaking the flow.
- [ ] Unsupported browsers or microphone permission/capture errors display clear user-facing diagnostics and seamlessly fall back to text input.
- [x] System asks clarifying questions when merchant, amount, timeframe, or issue details are missing or ambiguous.
- [x] Backend searches synthetic transactions strictly for the conversation's authorized account, supporting approximate amount and date matching.
- [x] When multiple candidate transactions match, all real candidates (within configured limit) are presented and the customer must explicitly select one.
- [x] After selection, the system collects the customer's explanation and prepares a structured dispute draft.
- [x] Customer can review the structured draft, request/make edits, cancel, or explicitly confirm.
  *(Backend complete in Milestones 6–7 via `GET/PATCH .../draft` and `/confirmation` endpoints; Customer Portal UI remains for frontend milestone.)*
- [ ] Case-created confirmation screen displays the persisted case number, linked transaction summary, and draft version.
  *(Backend `DisputeCaseResponse` / `GET .../case` implemented in Milestone 7; UI screen pending frontend milestone.)*

---

## 2. Architecture & Backend Authority

- [x] Gemini is called exclusively from the Python backend; zero API keys or Gemini SDK calls exist in `frontend/`.
- [x] Gemini model name is configurable via environment variable (`GEMINI_MODEL`).
- [x] All Gemini outputs are parsed and validated through Pydantic schemas.
- [x] Backend enforces all state transitions (`ConversationStateMachine`); frontend-supplied workflow states or transitions out of terminal states (`COMPLETED`, `CANCELLED`) are rejected.
- [x] Backend endpoints validate session ownership (`ConversationService.get_owned_conversation`) before reading or mutating any conversation and reject public `assistant`/`system` message role impersonation.
- [x] Public conversation creation (`POST /api/v1/conversations`), retrieval (`GET /api/v1/conversations/{session_reference}`), and paginated chronological message persistence (`POST`/`GET .../messages`) work deterministically without exposing internal `account_id` or fabricating AI replies.

---

## 3. Transaction & Confirmation Integrity

- [x] Cross-account transaction lookup or selection fails with an authorization/validation error.
- [x] Selecting a transaction ID that was not returned in `transaction_candidates` for that conversation is rejected.
- [x] Matching scores are used only for ranking candidates and are never treated as proof of fraud.
- [x] A dispute case cannot be created without explicit customer confirmation.
- [x] Any material modification to a draft increments `draft_version`, updates `content_hash`, logs invalidation, and invalidates prior confirmation.
- [x] Confirming against a stale draft version/hash is rejected.
- [x] Re-submitting confirmation or retrying case creation is idempotent and never produces duplicate cases for the same confirmed draft.

---

## 4. Observability & Operations Console

- [x] Persisted `agent_events` cover customer messages, agent responses, model requests/failures, state transitions, transaction searches, selections, orchestration leases/failures, draft preparation/corrections, confirmations/invalidations/expiries, and simulated case creation.
- [x] Hidden model chain-of-thought is never stored or displayed anywhere in the API (`OpsService` exposes sanitized observable events, inputs, outputs, drafts, and case timelines only).
- [x] Operations Console read-only backend APIs (`/api/v1/ops/dashboard`, `cases`, `cases/{case_reference}`, `conversations`, `conversations/{id}`, `conversations/{id}/events`, `processing`) are Bearer-protected (`OPS_API_KEY`) and derived strictly from persisted SQLite data (zero hardcoded or fabricated numbers).
- [ ] Operations Console frontend provides all 8 UI views:
  1. Overview
  2. Conversations
  3. Conversation Detail
  4. Cases
  5. Agent Quality
  6. Failures and Handoffs
  7. Evaluation
  8. Settings
- [x] Every metric, table row, and event timeline returned by the backend Operations API is derived strictly from persisted SQLite data (zero hardcoded or fabricated numbers).
  *(Operations Console `Overview`, `Dispute Cases` list, `Case Detail`, `Conversations` list, and `Conversation Detail` UI views added in Milestones 9–11; `Agent Activity` and `Processing & Failures` remain coming-soon placeholders until subsequent milestones.)*

---

## 5. Security & Simulation Boundaries

- [x] No real banking APIs or real payment rails are contacted.
- [x] Prompts and validation reject/never request OTP, UPI PIN, ATM PIN, CVV, passwords, or full card numbers.
- [x] Secrets (`GEMINI_API_KEY`, `OPS_API_KEY`, confirmation tokens, hashes, lease tokens) never appear in logs, error payloads, or API responses.

---

## 6. Verification & Testing Quality

- [x] Backend `pytest` suite passes after final edits with real assertions covering state machine, transaction scoping, draft/confirmation integrity, idempotency, Gemini schema/failure handling, and ops endpoints.
- [x] Frontend TypeScript typecheck, ESLint, Vitest unit/component suite, and Vite production build succeed cleanly without errors.
- [x] All claimed behaviors have been directly executed and observed.
