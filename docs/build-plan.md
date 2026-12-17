# DisputeLine Incremental Build Plan

Development proceeds strictly in small, verifiable milestones. Each milestone requires inspection, implementation, test execution, and explicit user approval before moving to the next.

> **Actual Implemented Milestone Progression (Updated through Milestone 11):**
> - **M0:** Project initialization, architecture, design decisions, and repository skeleton (Approved).
> - **M1 / M1.1:** Backend core, SQLite database, synthetic data seeder, and health endpoints (Approved).
> - **M2 / M2.1:** Deterministic conversation state machine, session ownership, message security, and event logging (Approved).
> - **M3 / M3.1 / M3.2:** Account-scoped transaction discovery, normalized scoring, signal sufficiency, and candidate selection (Approved).
> - **M4 / M4.1:** Gemini structured language understanding, prompt-injection JSON envelope isolation, and Pydantic validation (Approved).
> - **M5 / M5.1 / M5.1.1:** Backend-controlled multi-turn orchestration, context merge, bounded processing leases, and CAS fencing (Approved).
> - **M6 / M6.1:** Explanation collection, multi-turn clarification, completeness rules, versioned `DisputeDraft`, optimistic `PATCH` CAS (`expected_version`), and no-op checks (Approved).
> - **M7:** Two-step explicit customer confirmation (`DisputeConfirmation` hashed tokens, draft version/hash binding, invalidation on draft edits, idempotent cancellation), atomic CAS case creation (`DisputeCase` simulated intake records only), and strict Gemini boundary (Approved).
> - **M8 / M8.1:** Read-only Operations Console Backend (`/api/v1/ops/*`), fail-closed `OPS_API_KEY` SHA-256 constant-time Bearer boundary, recursive Unicode/secret redaction, bounded detail pagination, and metric integrity audit (Approved).
> - **M9:** Operations Console Frontend Foundation (`frontend/`) — in-memory Bearer login, protected `/ops/*` shell & navigation, centralized typed Fetch client (`opsApiClient`), live `GET /api/v1/ops/dashboard` Overview page, coming-soon placeholders for subsequent ops views, and preserved `/` separation (Approved).
> - **M10:** Operations Console: Dispute Cases (`OpsCasesPage` at `/ops/cases` and `OpsCaseDetailPage` at `/ops/cases/:caseReference`) — strictly read-only case search, server-backed filtering/sorting, `limit`/`offset` pagination, transaction snapshot & customer-vs-summary inspection, chronological lifecycle events, and `401`/`404`/`503` state handling (Approved).
> - **M11 (Current):** Operations Console: Conversations & Journey Inspection (`OpsConversationsPage` at `/ops/conversations` and `OpsConversationDetailPage` at `/ops/conversations/:conversationId`) — read-only conversation list, server-backed state/session/date filters, pagination, merged customer/assistant/system timeline, transaction discovery batches, AI processing diagnostics, extracted context & provenance, verbatim explanation vs AI summary separation across draft versions, confirmations, linked case bidirectional navigation, and server-filtered workflow events (`GET /api/v1/ops/conversations/{conversation_id}/events`).

---

## Milestone 0 — Project Initialization & Architecture (Current: Prompt Zero)

- **Scope:** Inspect workspace and local toolchain (`py`, `node`, `npm`, `git`), identify environment constraints, establish monorepo directory structure, `.gitignore`, and foundational documentation.
- **Verification:** Directory tree exists, docs accurately reflect locked stack and non-negotiable invariants, no premature app code or secrets added.

---

## Milestone 1 — Backend Core, Database Schema & Synthetic Data Seeder

- **Scope:**
  - Initialize `backend/` Python virtual environment (`py -3.11 -m venv`), dependencies (`fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `sqlalchemy`, `pytest`, `httpx`, `google-genai`), and `.env.example`.
  - Implement `config.py`, SQLAlchemy `models.py` (all domain + observability tables), `base.py`, and deterministic synthetic banking data `seed.py` (multiple synthetic accounts and realistic transactions for exact, fuzzy, multiple-match, and zero-match scenarios).
  - Implement `/health` endpoint and basic session creation/inspection tests.
- **Verification:** `pytest` verifies schema creation, deterministic seeding, and health endpoint.

---

## Milestone 2 — Deterministic State Machine, Transaction Search & Candidate Validation

- **Scope:**
  - Implement `transaction_service.py`: account-scoped approximate search (merchant similarity, amount tolerance, date window), ranking explanations, and persisted `transaction_candidates`.
  - Implement strict candidate selection validation (reject transaction IDs outside the current conversation's returned candidates or belonging to another account).
  - Implement `orchestrator.py` state transitions up to `COLLECTING_EXPLANATION`, plus `workflow_events` and `tool_executions` logging.
- **Verification:** Pytest suite covering exact match, approximate match, multi-match disambiguation, cross-account isolation, and forged transaction ID rejection.

---

## Milestone 3 — Draft Versioning, Explicit Confirmation & Idempotent Case Creation

- **Scope:**
  - Implement `draft_service.py`: build structured dispute draft with `version` and `content_hash`; handle material edits that increment version and invalidate prior confirmation.
  - Implement `case_service.py`: validate explicit confirmation against active `(draft_id, draft_version, content_hash)`, create `dispute_cases` idempotently, and handle cancellation and human handoff transitions.
  - Expose Customer Portal REST endpoints (`backend/app/api/customer.py`) with session ownership verification.
- **Verification:** Pytest integration tests proving no case without confirmation, material edit invalidation, duplicate submission idempotency, cancellation, and ownership checks.

---

## Milestone 4 — Google Gemini Backend Integration & Failure Handling

- **Scope:**
  - Implement `gemini_client.py` using backend-only `GEMINI_API_KEY` and env-configured `GEMINI_MODEL`.
  - Enforce Pydantic-validated structured output for intent/entity extraction, issue classification, clarifying questions, and handoff suggestions.
  - Log every model call (`model_calls`) and failure/fallback/handoff (`workflow_events`, `handoffs`) without exposing hidden chain-of-thought or API keys.
  - Support a deterministic test/mock adapter in Pytest so unit/integration tests run reliably offline, plus optional live Gemini smoke test when key is configured.
- **Verification:** Pytest tests for valid structured extraction, malformed output recovery, API failure handoff/fallback, and sensitive-info guardrail enforcement.

---

## Milestone 5 — Operations Console API & Evaluation Runner

- **Scope:**
  - Implement `backend/app/api/ops.py` endpoints backed exclusively by persisted SQLite records:
    - Overview aggregates
    - Conversations list & full Conversation Detail (transcript, events, tool executions, model calls, candidates, drafts, confirmations, case)
    - Cases list
    - Agent Quality metrics (derived from persisted turns, retries, clarifications, confirmations)
    - Failures and Handoffs
    - Evaluation runs & results (`evaluation.py` running curated synthetic scenarios against the orchestrator)
    - Settings (read-only safe configuration status, never exposing secrets)
- **Verification:** Pytest tests verifying every ops endpoint returns accurate DB-derived data (including zero/empty states) and never leaks secrets.

---

## Milestone 6 — Frontend Foundation & Customer Portal (Voice + Text)

- **Scope:**
  - Scaffold `frontend/` with Vite, React, TypeScript, Tailwind CSS, Lucide icons, and typed API client.
  - Build Customer Portal: clear demo-mode banner, start conversation, push-to-talk `SpeechRecognition` + `SpeechSynthesis` controls + always-available text fallback, explicit unsupported-browser/mic-error handling, transcript, transaction candidate selector, dispute draft review/edit, explicit confirmation/cancellation, and case-created confirmation screen.
- **Verification:** TypeScript build (`tsc --noEmit`), Vite production build, frontend component/hook tests, and manual/live end-to-end verification against FastAPI backend.

---

## Milestone 7 — Operations Console UI & End-to-End Verification

- **Scope:**
  - Build all 8 Operations Console views (`Overview`, `Conversations`, `Conversation Detail`, `Cases`, `Agent Quality`, `Failures & Handoffs`, `Evaluation`, `Settings`).
  - Run full backend + frontend test suites, capture verified screenshots into `screenshots/`, add curated scripts/scenarios in `demo/`, and update documentation with exact runbooks.
- **Verification:** Full end-to-end walkthrough across happy path, multi-match disambiguation, draft edit invalidation, duplicate-submit prevention, mic fallback, and ops inspection.
