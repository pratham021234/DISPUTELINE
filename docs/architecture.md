# DisputeLine Architecture

## 1. System Boundary & Simulation Scope

DisputeLine (`disputeline-ai`) is a self-contained dispute intake and operations platform operating exclusively on **synthetic banking data**.

- **No external banking connectivity:** All accounts, cards, and transactions live in a local SQLite database seeded with synthetic records.
- **Backend-only AI boundary:** Only the FastAPI backend communicates with the Google Gemini API using environment-configured credentials (`GEMINI_API_KEY`, `GEMINI_MODEL`). The browser never receives API keys or calls Gemini directly.
- **Two first-class interfaces:**
  1. **Customer Portal:** Voice-first (push-to-talk) and text-capable banking dispute intake flow with explicit demo-mode indicators.
  2. **Operations Console:** Internal observability and quality inspection workspace powered exclusively by persisted backend records.

---

## 2. High-Level Component Architecture

```mermaid
flowchart LR
    subgraph Client["Frontend (React + TypeScript + Vite)"]
        CP["Customer Portal\n(Push-to-Talk Voice + Text)"]
        OC["Operations Console\n(Overview, Conversations, Cases, Eval)"]
        WS["Browser Web Speech API\n(SpeechRecognition / SpeechSynthesis)"]
        CP <--> WS
    end

    subgraph Backend["Backend (FastAPI + Pydantic)"]
        API["REST API Endpoints\n(Session & Ownership Guards)"]
        ORCH["Conversation Orchestrator\n& Deterministic State Machine"]
        TX["Transaction Search &\nSelection Validator"]
        DRAFT["Draft Builder &\nConfirmation Validator"]
        CASE["Idempotent Case Service"]
        LLM["Gemini Structured Client\n(Pydantic Output Validation)"]
        OBS["Observability & Audit Logger"]
    end

    subgraph Storage["Persistence (SQLAlchemy + SQLite)"]
        DB[("SQLite Database\nSynthetic Accounts, Transactions,\nConversations, Events, Cases, Evals")]
    end

    GEMINI["Google Gemini API"]

    CP -->|"Fetch JSON (REST)"| API
    OC -->|"Fetch JSON (REST)"| API
    API --> ORCH
    ORCH --> LLM
    LLM -->|"Structured JSON"| GEMINI
    ORCH --> TX
    ORCH --> DRAFT
    ORCH --> CASE
    API --> OBS
    ORCH --> OBS
    TX --> DB
    DRAFT --> DB
    CASE --> DB
    OBS --> DB
```

---

## 3. Target Monorepo Directory Layout

```text
disputeline-ai/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI app entry point, CORS, error handlers, router registration
│   │   ├── core/
│   │   │   ├── config.py           # Environment-driven settings (DB URL, app env, CORS)
│   │   │   └── database.py         # SQLAlchemy engine, session lifecycle, init_db, health check
│   │   ├── models/                 # SQLAlchemy ORM models (demo_accounts, transactions, conversations, messages, agent_events, transaction_candidates, conversation_contexts, message_process_records, dispute_drafts, dispute_confirmations, dispute_cases)
│   │   ├── schemas/                # Pydantic request/response schemas (health, conversation, transaction_search, understanding, orchestration, draft, confirmation, ops)
│   │   ├── seed/
│   │   │   └── seed_demo_data.py   # Deterministic synthetic banking data seeder
│   │   ├── services/
│   │   │   ├── exceptions.py       # Structured domain exceptions mapped to HTTP errors
│   │   │   ├── sensitive_data.py   # Pre-persistence credential & solicitation detector / redactor
│   │   │   ├── event_service.py    # Sanitized observable AgentEvent persistence
│   │   │   ├── conversation_state_machine.py # Backend-owned deterministic state machine
│   │   │   ├── conversation_service.py       # Session creation, account scoping, ownership checks
│   │   │   ├── message_service.py  # Message validation, normalization, persistence, internal assistant messages, history
│   │   │   ├── transaction_search_service.py # Account-scoped deterministic search, scoring, candidate selection
│   │   │   ├── gemini_client.py    # Backend-only Google Gemini SDK adapter with timeout & error normalization
│   │   │   ├── conversation_understanding_service.py # Untrusted-message & explanation interpretation + Pydantic validation
│   │   │   ├── dispute_draft_service.py      # Multi-turn explanation merge, completeness, versioned DisputeDraft & corrections
│   │   │   ├── conversation_orchestration_service.py # Multi-turn context merge, clarification, search & draft orchestration + lease fencing
│   │   │   ├── dispute_confirmation_service.py # Two-step confirmation intent, draft binding, cancellation & simulated case intake
│   │   │   ├── ops_auth.py         # Fail-closed OPS_API_KEY constant-time Bearer authorization guard
│   │   │   └── ops_service.py      # Strictly read-only SQL aggregation & sanitized observability queries
│   │   │   # Planned in Milestones 9+: evaluation.py
│   │   └── api/
│   │       └── routes/
│   │           ├── health.py       # GET /health, GET /health/db
│   │           ├── conversations.py # /api/v1/conversations lifecycle, messages, /interpret & /process
│   │           ├── transactions.py  # /api/v1/conversations/{session_reference}/transactions/search & /select
│   │           ├── drafts.py       # /api/v1/conversations/{session_reference}/draft (GET/PATCH) & /explanation-status
│   │           ├── confirmations.py # /api/v1/conversations/{session_reference}/confirmation, /confirmation/confirm, /confirmation/cancel & /case
│   │           └── ops.py          # Read-only /api/v1/ops/{dashboard,cases,conversations,processing} endpoints (Bearer-protected)
│   ├── tests/                      # Pytest unit, state-machine, isolation, and API tests
│   ├── requirements.txt
│   ├── pytest.ini
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── api/                    # Typed Fetch API client (opsClient.ts), contracts (opsTypes.ts) & client tests
│   │   ├── auth/                   # In-memory OpsAuthContext (OPS_API_KEY Bearer session without storage persistence)
│   │   ├── components/
│   │   │   └── ops/                # OpsLayout, ProtectedOpsRoute, CaseStatusBadge, ConversationStateBadge, MetricCard, BreakdownListCard, SimulationNoticeBanner, OpsStatePanels
│   │   ├── pages/                  # CustomerPortalPlaceholderPage (/), OpsLoginPage, OpsDashboardPage, OpsCasesPage (/ops/cases), OpsCaseDetailPage (/ops/cases/:caseReference), OpsConversationsPage (/ops/conversations), OpsConversationDetailPage (/ops/conversations/:conversationId), OpsComingSoonPage & tests
│   │   ├── utils/                  # Currency, UTC timestamp, enum & reference formatters (formatters.ts)
│   │   ├── test/                   # Vitest + @testing-library/jest-dom setup
│   │   ├── App.tsx                 # Route separation (/ vs /ops/login vs protected /ops/*)
│   │   ├── index.css
│   │   └── main.tsx
│   ├── .env.example                # VITE_API_BASE_URL only (never stores OPS_API_KEY)
│   ├── eslint.config.js
│   ├── index.html
│   ├── package.json
│   ├── postcss.config.js
│   ├── tailwind.config.ts
│   ├── tsconfig.json
│   └── vite.config.ts
├── docs/
│   ├── architecture.md
│   ├── design-decisions.md
│   ├── build-plan.md
│   └── acceptance-criteria.md
├── screenshots/                    # Verified milestone screenshots
├── demo/                           # Synthetic demo scenarios and walkthrough scripts
├── .gitignore
└── README.md
```

---

## 4. Backend-Owned Conversation State Machine

The backend is the single source of truth for conversation state (`backend/app/services/conversation_state_machine.py`). Neither clients nor future Gemini outputs can directly mutate `conversations.current_state`.

### Initial Workflow States

- `GREETING` (initial state on conversation creation)
- `ISSUE_COLLECTION` (active once the customer submits an initial message; also the state returned to after an empty search)
- `TRANSACTION_SEARCH` (transient backend search state entered during `POST .../transactions/search`)
- `TRANSACTION_SELECTION` (active when >= 1 candidate is returned; allows `POST .../transactions/select` or refined re-search)
- `EXPLANATION_COLLECTION` (active after valid candidate selection)
- `DRAFT_REVIEW` *(activated in Milestone 4+)*
- `CONFIRMATION` *(activated in Milestone 4+)*
- `COMPLETED` *(terminal)*
- `CANCELLED` *(terminal)*
- `ERROR` *(recoverable error state -> `ISSUE_COLLECTION` or `CANCELLED`)*

```mermaid
stateDiagram-v2
    [*] --> GREETING
    GREETING --> ISSUE_COLLECTION: Customer submits initial message
    ISSUE_COLLECTION --> TRANSACTION_SEARCH: Sufficient search criteria collected
    TRANSACTION_SEARCH --> TRANSACTION_SELECTION: Candidate transactions returned
    TRANSACTION_SEARCH --> ISSUE_COLLECTION: No match / refine query
    TRANSACTION_SELECTION --> EXPLANATION_COLLECTION: Verified candidate selected
    TRANSACTION_SELECTION --> ISSUE_COLLECTION: Customer rejects candidates
    TRANSACTION_SELECTION --> TRANSACTION_SEARCH: Re-run search
    EXPLANATION_COLLECTION --> DRAFT_REVIEW: Explanation collected & draft built
    DRAFT_REVIEW --> CONFIRMATION: Ready for explicit confirmation
    DRAFT_REVIEW --> EXPLANATION_COLLECTION: Edit requested
    CONFIRMATION --> COMPLETED: Valid confirmation & idempotent case created
    CONFIRMATION --> DRAFT_REVIEW: Material draft edit invalidates confirmation
    GREETING --> CANCELLED
    ISSUE_COLLECTION --> CANCELLED
    TRANSACTION_SEARCH --> CANCELLED
    TRANSACTION_SELECTION --> CANCELLED
    EXPLANATION_COLLECTION --> CANCELLED
    DRAFT_REVIEW --> CANCELLED
    CONFIRMATION --> CANCELLED
    GREETING --> ERROR
    ISSUE_COLLECTION --> ERROR
    TRANSACTION_SEARCH --> ERROR
    TRANSACTION_SELECTION --> ERROR
    EXPLANATION_COLLECTION --> ERROR
    DRAFT_REVIEW --> ERROR
    CONFIRMATION --> ERROR
    ERROR --> ISSUE_COLLECTION
    ERROR --> CANCELLED
```

### State Invariants

1. **Terminal states are final:** `COMPLETED` and `CANCELLED` have zero outgoing transitions. New customer messages to a terminal conversation are rejected with `409 Conflict` (`CONVERSATION_TERMINAL_STATE`).
2. **Every transition is audited:** `ConversationStateMachine.transition(...)` updates `conversations.current_state` and `updated_at`, and records a `STATE_TRANSITION` `AgentEvent` containing the previous state, target state, and concise reason. Rejected transitions record `VALIDATION_FAILED` and raise `InvalidStateTransitionError`.
3. **No skipping to case creation:** `COMPLETED` is reachable only via `CONFIRMATION` once draft/case services are added in Milestone 3+.
4. **Candidate validation (Milestone 3+):** Transitioning out of `TRANSACTION_SELECTION` will require a verified candidate ID returned for that conversation and account.
5. **Sensitive data guard:** `sensitive_data.detect_sensitive_data` inspects inbound customer messages *before persistence* and rejects identifiable OTPs, UPI/ATM PINs, CVVs, passwords, and 13–19 digit payment-card numbers (`422 SENSITIVE_DATA_REJECTED`), recording only a sanitized `VALIDATION_FAILED` category event without persisting or echoing the raw value. `EventService.sanitize_summary` also redacts matching patterns from audit summaries. Because pattern-based detection cannot guarantee catching every obfuscated or context-dependent secret, it serves as a defense-in-depth guardrail alongside UI/prompt warnings.

### Conversation, Understanding, Orchestration, Transaction, Draft & Confirmation API Endpoints (Milestones 2–7)

| Method | Path | Purpose | Status Codes |
| --- | --- | --- | --- |
| `POST` | `/api/v1/conversations` | Create a new conversation bound to `DEMO-ACCT-001` in `GREETING` state | `201`, `503` |
| `GET` | `/api/v1/conversations/{session_reference}` | Retrieve current state and status for an owned conversation | `200`, `404` |
| `POST` | `/api/v1/conversations/{session_reference}/messages` | Validate, normalize, and persist a `customer` message (no fabricated AI reply) | `201`, `404`, `409`, `422` |
| `GET` | `/api/v1/conversations/{session_reference}/messages` | Retrieve paginated chronological messages (`limit` 1–200, `offset` >= 0) | `200`, `404`, `422` |
| `POST` | `/api/v1/conversations/{session_reference}/interpret` | Interpret an existing customer message via Gemini without mutating state | `200`, `404`, `409`, `422`, `502`, `503`, `504` |
| `POST` | `/api/v1/conversations/{session_reference}/process` | Idempotent multi-turn orchestration across search, explanation collection, draft review, and confirmation boundary | `200`, `403`, `404`, `409`, `422`, `500`, `502`, `503`, `504` |
| `POST` | `/api/v1/conversations/{session_reference}/transactions/search` | Account-scoped deterministic transaction search & candidate batch persistence | `200`, `404`, `409`, `422` |
| `POST` | `/api/v1/conversations/{session_reference}/transactions/select` | Verify batch/candidate ownership and select transaction -> `EXPLANATION_COLLECTION` | `200`, `403`, `404`, `409`, `422` |
| `GET` | `/api/v1/conversations/{session_reference}/draft` | Retrieve active structured `DisputeDraft` and immutable transaction snapshot | `200`, `403`, `404`, `409` |
| `PATCH` | `/api/v1/conversations/{session_reference}/draft` | Apply validated corrections with `expected_version` CAS, invalidating pending confirmations | `200`, `403`, `404`, `409`, `422`, `500` |
| `GET` | `/api/v1/conversations/{session_reference}/explanation-status` | Read-only status of collected explanation, missing/unknown fields, provenance, and draft readiness | `200`, `404` |
| `POST` | `/api/v1/conversations/{session_reference}/confirmation` | Create hashed pending confirmation bound to exact active draft (`DRAFT_REVIEW -> CONFIRMATION`, 0 cases) | `201`, `403`, `404`, `409`, `500` |
| `GET` | `/api/v1/conversations/{session_reference}/confirmation` | Retrieve confirmation lifecycle status without exposing raw `confirmation_reference` or hash | `200`, `404` |
| `POST` | `/api/v1/conversations/{session_reference}/confirmation/confirm` | Consume pending confirmation via CAS and atomically create one simulated `DisputeCase` -> `COMPLETED` | `200`, `403`, `404`, `409`, `422`, `500`, `503` |
| `POST` | `/api/v1/conversations/{session_reference}/confirmation/cancel` | Cancel pending confirmation idempotently -> `DRAFT_REVIEW` (0 cases) | `200`, `404`, `409`, `422`, `500` |
| `GET` | `/api/v1/conversations/{session_reference}/case` | Retrieve the simulated `DisputeCase` associated with an owned conversation | `200`, `403`, `404`, `503` |

### Standardized Error Format & Event Naming

- Domain errors inherit from `DisputeLineError` and serialize as:
  `{"error": {"code": "<ERROR_CODE>", "message": "<human-readable message>", "details": {...}}}`
- Current `AgentEvent.event_type` values: `CONVERSATION_CREATED`, `MESSAGE_RECEIVED`, `STATE_TRANSITION`, `VALIDATION_FAILED`, `TRANSACTION_SEARCH_STARTED`, `TRANSACTION_SEARCH_COMPLETED`, `TRANSACTION_SEARCH_EMPTY`, `TRANSACTION_SELECTED`, `UNDERSTANDING_STARTED`, `UNDERSTANDING_COMPLETED`, `UNDERSTANDING_FAILED`, `INVALID_MODEL_OUTPUT`, `ORCHESTRATION_STARTED`, `ORCHESTRATION_LEASE_RECOVERED`, `ORCHESTRATION_LEASE_EXPIRED`, `ORCHESTRATION_COMPLETED`, `ORCHESTRATION_FAILED`, `CONTEXT_UPDATED`, `CLARIFICATION_REQUESTED`, `TRANSACTION_SEARCH_TRIGGERED`, `TRANSACTION_CANDIDATES_PRESENTED`, `NO_TRANSACTIONS_FOUND`, `EXPLANATION_COLLECTED`, `DRAFT_PREPARED`, `DRAFT_CORRECTED`, `CONFIRMATION_REQUESTED`, `CONFIRMATION_CONFIRMED`, `CONFIRMATION_CANCELLED`, `CONFIRMATION_INVALIDATED`, `CONFIRMATION_EXPIRED`, `DISPUTE_CASE_CREATED`.
- Current `AgentEvent.event_status` values: `SUCCESS`, `FAILED`.

### Read-Only Operations Console Backend (Milestone 8 / Audited 8.1) & Frontend (Milestones 9–11)

- **Operations Frontend Architecture (Milestones 9–11):**
  - **Route separation (`App.tsx`):** `/` renders `CustomerPortalPlaceholderPage` (explicitly preserving separation from Operations Console until the customer portal UI milestone); `/ops/login` hosts the dedicated Operations sign-in form; protected `/ops/*` routes wrap `OpsLayout` inside `ProtectedOpsRoute` (`/ops/overview` live dashboard, `/ops/cases` live Dispute Cases list, `/ops/cases/:caseReference` read-only Case Detail inspection, `/ops/conversations` live Conversations list, `/ops/conversations/:conversationId` read-only Conversation Journey Detail inspection, plus clearly labelled coming-soon views for `/ops/activity` and `/ops/processing`).
  - **Dispute Cases UI & Known Limitations (Milestone 10):** `OpsCasesPage` renders summary cards, server-backed filters (`case_reference` debounced/submit search, `status`, `issue_category`, `created_from`/`created_to`, `sort_by`, `sort_order`), `limit`/`offset` pagination, and clickable rows. Because `GET /api/v1/ops/cases` does not yet filter by `merchant` or `transaction_reference` server-side, those are displayed in the table without fabricating client-side filter controls. `OpsCaseDetailPage` renders Case Overview, Verified Synthetic Transaction Snapshot, Dispute Information (explicitly separating customer `explanation` from `structured_summary`), read-only Conversation Reference (`conversation_id`, `session_reference`, and direct link to `/ops/conversations/:conversationId`), and chronological `lifecycle_events`, with zero mutation controls.
  - **Conversations & Journey Inspection UI & Known Limitations (Milestone 11):** `OpsConversationsPage` renders summary metrics (overall matching total + current page window + current-page state breakdown), server-backed filters (`session_reference`, `state`, `created_from`/`created_to`, `sort_by`, `sort_order`), `limit`/`offset` pagination, linked case references (`/ops/cases/:caseReference`), and row navigation. Unsupported filters (`conversation_id`, `demo_account`, `updated_from`/`updated_to`, `processing_status`) are omitted rather than simulated client-side. `OpsConversationDetailPage` renders Conversation Header (explicitly noting that synthetic `account_id` remains server-scoped), Confirmation Lifecycle & Linked Case (`confirmations` without raw tokens/hashes + `/ops/cases/:caseReference` link), unified chronological Customer/Assistant/System Milestone timeline (with `MessageProcessRecord` status tags and `messages` pagination), Extracted Conversation Context (`null` shown explicitly as `Unknown / Not collected`, `fields_requiring_clarification`, `field_provenance`), Transaction Discovery batches (`match_score` explicitly labelled as a deterministic ranking signal, never proof of identity or fraud), Dispute Explanation & Draft History (separating verbatim `explanation` from AI `structured_summary`, `transaction_snapshot`, and `field_provenance`, omitting `content_hash`), AI Processing & Understanding Records (highlighting isolated per-turn failures), and server-filtered/paginated `Workflow & Agent Events` via `GET /api/v1/ops/conversations/{conversation_id}/events` (`event_type`, `event_status`, `limit`/`offset`). `AbortController` + synchronous state reset prevent stale responses during rapid conversation route switches.
  - **In-memory auth flow (`OpsAuthContext` + `OpsLoginPage`):** Password-style input clears immediately on submission, validates non-empty credentials live against `GET /api/v1/ops/dashboard` (`Authorization: Bearer <key>`), surfaces explicit `401 OPS_UNAUTHORIZED`, `503 OPS_NOT_CONFIGURED`, and network diagnostics, stores the key strictly in React `useState` memory (zero `localStorage`, `sessionStorage`, `IndexedDB`, cookies, URL parameters, `console.*`, or `VITE_OPS_API_KEY`), and automatically revokes the in-memory key back to `/ops/login` if a protected request returns `401`.
  - **Centralized typed Fetch client (`opsApiClient`):** Configured via `VITE_API_BASE_URL` (default `http://127.0.0.1:8000`), enforces `credentials: 'omit'` and `cache: 'no-store'`, normalizes `401`/`503`/`502`/`504`/`404`/`422`/network/malformed responses into `OpsApiError`, validates JSON payload shapes before rendering, never retries auth failures, and covers all 7 `/api/v1/ops/*` endpoints (`getDashboard`, `listCases`, `getCaseDetail`, `listConversations`, `getConversationDetail`, `listConversationEvents`, `listProcessingRecords`).

All `/api/v1/ops/*` endpoints are strictly HTTP `GET` routes protected by `require_ops_auth` (`HTTPBearer(auto_error=False)` + constant-time SHA-256 `hmac.compare_digest` against `SecretStr` `OPS_API_KEY`; unconfigured key fails closed with `503 OPS_NOT_CONFIGURED`; missing, malformed, tab/multi-space, or incorrect credentials return a uniform `401 OPS_UNAUTHORIZED`).

| Method | Path | Purpose | Status Codes |
| --- | --- | --- | --- |
| `GET` | `/api/v1/ops/dashboard` | SQL aggregates distinguishing entity counts, event totals, processing attempts, unique affected conversations & outstanding work | `200`, `401`, `503` |
| `GET` | `/api/v1/ops/cases` | Paginated simulated case list with reference/status/category/date filtering and deterministic sort | `200`, `401`, `422`, `503` |
| `GET` | `/api/v1/ops/cases/{case_reference}` | Full simulated case detail, transaction snapshot, and chronological lifecycle events (capped at `200`) | `200`, `401`, `404`, `503` |
| `GET` | `/api/v1/ops/conversations` | Paginated conversations with state/session/date filters and batched counts (no N+1) | `200`, `401`, `422`, `503` |
| `GET` | `/api/v1/ops/conversations/{conversation_id}` | Bounded conversation inspection (`message_limit`/`offset`, `event_limit`/`offset` `1..500`, child caps `200`) | `200`, `401`, `404`, `422`, `503` |
| `GET` | `/api/v1/ops/conversations/{conversation_id}/events` | Paginated chronological event timeline filterable by `event_type` and `event_status` | `200`, `401`, `404`, `422`, `503` |
| `GET` | `/api/v1/ops/processing` | Paginated orchestration `MessageProcessRecord` inspection (`status`, `conversation_id`, `has_error`) | `200`, `401`, `422`, `503` |

- **Recursive Privacy & Redaction Rules:** Responses omit `OPS_API_KEY`, `GEMINI_API_KEY`, raw `confirmation_reference` tokens, SHA-256 `reference_hash`, `confirmed_content_hash`, `draft_content_hash`, `content_hash`, `lease_token`, raw `response_payload`, database URLs, and internal `account_id`. Recursive sanitization normalizes Unicode dashes/zero-width/compatibility characters and masks credentials, configured keys, Bearer headers, DB URIs, and Python tracebacks across strings, snapshots, and nested provenance structures.
- **Dashboard Metric Distinction (Replay-Safe):**
  - **Event totals:** `total_agent_events`, `total_transaction_searches` (`TRANSACTION_SEARCH_COMPLETED` + `TRANSACTION_SEARCH_EMPTY`; excludes replays), and `validation_failures` (`VALIDATION_FAILED`).
  - **Historical processing & AI failures:** `total_processing_attempts` (`SUM(MessageProcessRecord.attempt_count)` across initial + retries + lease recoveries), `failed_processing_attempts` (`ORCHESTRATION_FAILED` + `ORCHESTRATION_LEASE_EXPIRED` — at most one per attempt), and `failed_understanding_attempts` (`UNDERSTANDING_FAILED` + `INVALID_MODEL_OUTPUT`).
  - **Unique affected conversations:** `unique_conversations_with_failures` (`COUNT(DISTINCT conversation_id)` across `FAILED` events).
  - **Current outstanding work:** `nonterminal_conversations`, `pending_confirmations`, `active_processing_records` (`status='PROCESSING'`), `unresolved_failed_processing_records` (`status='FAILED'`), and `processing_records_by_status`.

### Explicit Confirmation & Simulated Case Creation (Milestone 7)

> **Simulation Boundary:** DisputeLine creates simulated dispute intake records in local SQLite (`dispute_cases`, `is_simulated=true`, `status='SUBMITTED'`) only. It **never** submits disputes to real banks, contacts card networks/payment rails, or triggers reversals/refunds.

- **Two-step confirmation intent & hashed reference (`dispute_confirmations`):**
  1. `POST .../confirmation` verifies `DRAFT_REVIEW` / `CONFIRMATION`, active `READY_FOR_REVIEW` draft completeness, verified selected transaction, and absence of an existing case; invalidates any prior `PENDING` confirmation for the conversation; generates a 128-bit opaque `conf_<hex>` token (`secrets.token_hex(16)`); persists only its SHA-256 `reference_hash` bound to `(conversation_id, draft_id, draft_version, draft_content_hash, transaction_id, expires_at)`; transitions `DRAFT_REVIEW -> CONFIRMATION`; and returns `confirmation_reference` once.
  2. `GET .../confirmation` reports status without returning `confirmation_reference` or `reference_hash`. Raw tokens never appear in `AgentEvent` summaries or logs.
- **Draft-change invalidation & expiry:** Any material draft revision (`PATCH .../draft` or conversational correction in `CONFIRMATION`) atomically marks `PENDING` confirmations `INVALIDATED` and returns the state to `DRAFT_REVIEW` (or `EXPLANATION_COLLECTION` via `DRAFT_REVIEW` if incomplete). Expired confirmations transition `PENDING -> EXPIRED` (`CONFIRMATION -> DRAFT_REVIEW`) on confirmation attempt and cannot create cases.
- **Idempotent atomic case creation (`POST .../confirmation/confirm`):** Re-verifies active draft ID/version/hash and selected transaction, runs SQL CAS `UPDATE dispute_confirmations SET status='CONFIRMED', confirmed_at=:now WHERE id=:id AND conversation_id=:conv AND status='PENDING' AND expires_at > :now`, inserts `DisputeCase` (`CASE-<12 HEX>`), links `dispute_case_id`, transitions `CONFIRMATION -> COMPLETED`, emits `CONFIRMATION_CONFIRMED` and `DISPUTE_CASE_CREATED`, and persists the completion message in one database transaction. Concurrent/repeated calls either replay the single created `DisputeCase` (`uq_dispute_cases_one_per_conversation`, `uq_dispute_cases_confirmation_id`, `uq_dispute_confirmations_one_confirmed_per_conv`) or reject stale/cancelled/invalidated/expired tokens with `409`.
- **Gemini boundary:** Natural-language replies like `"yes"` or `"I want to proceed"` through `/process` in `DRAFT_REVIEW` or `CONFIRMATION` are rejected as submission authorization and never create confirmation tokens, `DisputeCase` records, or `COMPLETED` transitions.

### Explanation Collection, Completeness & Structured Dispute Drafts (Milestone 6 / Audited 6.1)

- **Selected transaction immutability:** Every explanation, draft preparation, and correction step calls `DisputeDraftService.get_verified_selected_transaction` to verify the conversation has a persisted `TransactionCandidate(status='SELECTED')` belonging to `conversation.account_id`. The `transaction_snapshot` on `DisputeDraft` originates exclusively from the SQLite `Transaction` record; Gemini and public API requests cannot replace or modify ledger transaction fields.
- **Explanation understanding & categories:** `ConversationUnderstandingService.interpret_explanation` frames untrusted customer text inside the escaped JSON envelope (`\u003c`/`\u003e`) with `EXPLANATION_SYSTEM_INSTRUCTION` and validates `ExplanationInterpretation` (`extra="forbid"`), supporting all `IssueCategory` values (`FAILED_DEBIT`, `DUPLICATE_CHARGE`, `UNAUTHORIZED_TRANSACTION`, `REFUND_NOT_RECEIVED`, `INCORRECT_AMOUNT`, `SERVICE_OR_GOODS_NOT_RECEIVED`, `UNKNOWN`). `null` strictly preserves unknown status (never coerced to `False`), explicit unknowns populate `unknown_fields` (`UNKNOWN_BY_CUSTOMER`), and explicit rejections clear only the rejected field (`CLEARED_BY_CUSTOMER`). Explicit `CUSTOMER_CORRECTION` edits are never silently overwritten or appended over by subsequent non-correction AI paraphrases.
- **Backend completeness & multi-turn clarification:** Accumulated explanation slots, verbatim customer quotes (`raw_customer_notes` preserved separately from AI `structured_summary`), provenance, and asked keys persist in `ConversationContext.explanation_state`. The backend blocks draft creation until `issue_category`, `customer_explanation`, `actual_outcome`, and category-relevant required context (`expected_outcome` except unambiguous `UNAUTHORIZED_TRANSACTION`, `refund_reversal_details` or explicit unknown for `REFUND_NOT_RECEIVED`, and zero unresolved `CONFLICT`s) are satisfied. Consecutive identical clarification prompts are suppressed.
- **Draft versioning, optimistic CAS concurrency & corrections (`dispute_drafts`):** Once complete, `DisputeDraftService.prepare_or_update_draft` atomically supersedes prior active drafts (`status='SUPERSEDED'`), computes SHA-256 `content_hash`, inserts a new `DisputeDraft` (`draft_version` incremented, `status='READY_FOR_REVIEW'`), and transitions `EXPLANATION_COLLECTION -> DRAFT_REVIEW`. A partial unique index (`uq_dispute_drafts_one_active_per_conv`) physically enforces at most one active draft per conversation.
  - **`PATCH .../draft` concurrency & retry semantics:** Direct `PATCH` corrections do **not** use `MessageProcessRecord` leases; instead they enforce optimistic concurrency via required `expected_version` (and optional `expected_content_hash`) checked inside an atomic SQL compare-and-set `UPDATE ... WHERE draft_version = :expected_version AND status IN ('DRAFT', 'READY_FOR_REVIEW', 'INCOMPLETE')` executed *before* flushing `ConversationContext` changes. Stale or losing concurrent `PATCH` calls roll back completely, log `VALIDATION_FAILED` (`STALE_DRAFT_VERSION`), and return `409 STALE_DRAFT_VERSION`. True no-op corrections (`content_hash` and `status` unchanged) return `200` (`version_created=false`) without creating redundant versions. Failed corrections roll back atomically so retrying with the unchanged `expected_version` succeeds cleanly.
  - **Orchestration vs. `PATCH` interaction:** `ConversationOrchestrationService.process_customer_message` calls `db.expire_all()` upon entering its post-Gemini write transaction (`expire_on_commit=False` cache protection) so any concurrent `PATCH .../draft` commit made while Gemini was running is loaded cleanly before merging and creating the next version. Additive SQLite upgrades in `_ensure_additive_sqlite_columns` migrate `conversation_contexts` and `dispute_drafts` non-destructively. **No dispute case creation or confirmation occurs in Milestone 6 / 6.1.**

### Multi-Turn Context Merging, Clarification & Idempotency (Milestone 5 / Audited 5.1)

- **Persisted context (`conversation_contexts`):** Stores `issue_category`, `merchant`, `amount` (`Decimal`), `currency`, `transaction_date`, `payment_method`, `description`, `fields_requiring_clarification`, `field_provenance` (`EXTRACTED`, `CORRECTED`, `CLEARED_BY_CUSTOMER`, `CONFLICT`, `RESOLVED`), `last_search_signature`, `last_clarification_key`, `latest_customer_message_id`, and `context_version` in SQLite.
- **Deterministic merge rules:**
  1. Newly extracted explicit values fill missing fields (`EXTRACTED`).
  2. `null` extracted fields never overwrite previously known values *unless* the customer explicitly invalidated that specific field (`"No, that amount is incorrect"` -> `CLEARED_BY_CUSTOMER` with `previous_value`), in which case only that field is cleared and re-requested without discarding other context fields.
  3. Consistent re-mentions preserve existing provenance; explicit correction/contrast cues (`actually`, `sorry`, `I meant`, `correction`, `instead`, `not my card`, `no, it was`, `wrong ...`, `change ... to`) update the field (`CORRECTED` with `previous_value`).
  4. Differing values without an explicit correction cue clear the active field and mark `CONFLICT` with `candidate_values`, prompting disambiguation instead of silently guessing.
  5. `issue_category` is merged separately from transaction attributes and preserved across turns when follow-ups return `UNKNOWN`.
- **Search triggering, candidate invalidation & loop prevention:** Search runs only when `assess_search_signal_sufficiency` passes, no `CONFLICT` exists, and no field was explicitly invalidated without a replacement value in that turn. `last_search_signature` prevents repeating an identical 0-match search without new/changed criteria; consecutive identical assistant clarification strings are suppressed cleanly. From `TRANSACTION_SELECTION`, conflicting/invalidated criteria supersede `CANDIDATE` rows (`NOT_SELECTED`) and return cleanly to `ISSUE_COLLECTION`; once a candidate reaches `SELECTED`, downstream `EXPLANATION_COLLECTION` turns never alter or invalidate the selection.
- **Idempotency, bounded lease recovery & fencing (`message_process_records`):** Enforces `UNIQUE(message_id)` with `status` (`PROCESSING` -> `COMPLETED` / `FAILED`), `lease_token`, `processing_started_at`, `lease_expires_at` (`ORCHESTRATION_LEASE_SECONDS`, default `30.0s`), and `attempt_count`. The `PROCESSING` lease commits *before* the external Gemini call. Active leases reject concurrent workers with `409 MESSAGE_PROCESSING_IN_PROGRESS`; expired abandoned leases (or legacy pre-5.1 rows lacking `lease_expires_at`) recover safely via atomic SQL compare-and-set (`WHERE id = :id AND status = 'PROCESSING' AND lease_token = :old_token AND lease_expires_at <= :now`), stamping a new `lease_token` and logging `ORCHESTRATION_LEASE_RECOVERED`. Both finalization and failure-marking enforce `WHERE id = :id AND status = 'PROCESSING' AND lease_token = :claimed_token AND lease_expires_at > :now`: an expired worker is never permitted to commit finalization or failure updates even if no other worker has reclaimed the record yet—it receives `rowcount == 0`, rolls back all uncommitted writes (zero duplicate candidates/messages), logs `ORCHESTRATION_LEASE_EXPIRED`, and raises `409 ORCHESTRATION_LEASE_EXPIRED`. Fencing prevents stale database commits, though it cannot cancel an already-in-flight external Gemini API request once dispatched. `init_db` runs an idempotent `PRAGMA table_info` + `ALTER TABLE` + `CREATE INDEX IF NOT EXISTS` migration so existing SQLite databases upgrade cleanly with `ix_message_process_records_lease_expires_at` and zero data loss.

### Gemini Language Understanding Boundary (Milestone 4 / Audited 4.1)

- **Role & authority:** Gemini (`google-genai` SDK via `GoogleGeminiClient`) is used exclusively for natural-language classification (`IssueCategory`), transaction hint extraction (`ExtractedTransactionInfo`), clarification suggestions, and qualitative language-extraction indicators (`FieldConfidence`, `overall_confidence`). The backend exclusively owns workflow state, database access, transaction matching, candidate selection, and future draft/case operations.
- **Untrusted input isolation:** Customer text undergoes NFKC/invisible-character normalization (`normalize_for_security_scan`) and is serialized inside a strict JSON envelope (`{"conversation_context": ..., "untrusted_customer_message": ...}`) with `<` and `>` escaped as `\u003c` and `\u003e` so literal or Unicode-obfuscated XML delimiters cannot break out of data framing. `SYSTEM_INSTRUCTION` explicitly instructs the model to treat that field as untrusted data only.
- **Strict Pydantic validation:** `ConversationInterpretation` (`extra="forbid"`) validates controlled enums, positive 2-decimal `Decimal` amounts, ISO dates (2000–2100), `UPI`/`CARD` payment methods, bounded `[0.0, 1.0]` confidence floats, clarification consistency, and rejects sensitive credentials (including `AIza...` API-key patterns and zero-width obfuscated digits) or credential-solicitation phrasing (`502 INVALID_MODEL_OUTPUT`).
- **Error handling & non-fabrication:** Missing `GEMINI_API_KEY` (`503 GEMINI_NOT_CONFIGURED`), timeouts (`504 GEMINI_TIMEOUT`), rate limits (`503 GEMINI_RATE_LIMITED`), upstream errors (`503 GEMINI_SERVICE_UNAVAILABLE`), and malformed model outputs (`502 INVALID_MODEL_OUTPUT`) return controlled errors without echoing raw customer text, secrets, or prompts, and log `UNDERSTANDING_FAILED` / `INVALID_MODEL_OUTPUT` in `agent_events` without mutating conversation state.
- **Confidence semantics:** `field_confidence` and `overall_confidence` are **model-reported qualitative language-extraction indicators only**—they are not calibrated statistical probabilities, fraud probability, claim validity, or transaction identity confidence, and they can never independently trigger searches, state transitions, drafts, or cases.

### Deterministic Transaction Scoring & Batch Semantics (Milestone 3 / Audited 3.2)

- **Three distinct discovery concepts:**
  1. **Signal sufficiency (`assess_search_signal_sufficiency`):** Determines *before searching* whether the supplied criteria carry enough identifying information. Requires at least one primary identifying field (`merchant`, `amount`, or `transaction_date`), OR a `description` containing at least one distinctive non-generic token (`len >= 4`, excluding generic terms such as `"payment"`, `"synthetic"`, `"order"`, `"upi"`, `"card"`, `"charge"`). `payment_method` alone and generic `description`-only / `description + payment_method` inputs are rejected with `422 INSUFFICIENT_SEARCH_CRITERIA` and logged as `VALIDATION_FAILED` without mutating conversation state.
  2. **Match score (`score_transaction`):** Measures how closely a database record resembles the supplied criteria (`0.00–100.00`). Supporting-only searches (`description` without `merchant`/`amount`/`transaction_date`) normalize against a denominator floor (`10.00` for `description` only -> max `50.00`; `25.00` for `description + payment_method` -> max `60.00`) so they never falsely reach `100.00`.
  3. **Candidate threshold (`TRANSACTION_MIN_MATCH_SCORE = 40.00`):** Minimum numerical score required for a scored record to be offered as a candidate.
- **Account scoping & bounded fetch:** Queries filter strictly by `Transaction.account_id == conversation.account_id` ordered by `transaction_date DESC, id ASC` with `LIMIT 200` (plus a UTC-aware ±30 day SQL window when `transaction_date` is provided without `merchant`/`description`).
- **Final normalized scoring formula:**
  $$\text{score} = \operatorname{clamp}_{[0, 100]}\!\left(\frac{\max\!\left(0,\ \sum_{i \in S} w_i\right)}{\sum_{i \in S} W_i} \times 100\right)$$
  where $S$ is the set of **supplied** criteria only (omitted optional fields neither add to the numerator nor inflate the denominator $W_i$):
  - `merchant` ($W = 40.00$): exact (`40.00`), substring (`32.00` when query length `>= 3`, or exact token match when `< 3`), blended token/full `SequenceMatcher` fuzzy ratio (`>= 0.70` -> `ratio * 34`, `>= 0.55` -> `ratio * 20`).
  - `amount` ($W = 30.00$): exact (`30.00`), within $\max(5.00, 5\%)$ (`24.00`), within $\max(15.00, 15\%)$ (`15.00`).
  - `transaction_date` ($W = 15.00$): exact UTC date (`15.00`), ±1 day (`12.00`), ±2–3 days (`9.00`), ±4–`TRANSACTION_DATE_TOLERANCE_DAYS` (default `7`) (`5.00`).
  - `payment_method` ($W = 10.00$): agreement (`+10.00`), conflict (`-15.00` penalty).
  - `description` ($W = 5.00$): supporting signal only (`substring` `5.00`, token overlap `>= 0.35` proportional).
  - *Primary-signal guard:* If non-method criteria are supplied and none yield a positive signal, the row is excluded even if `payment_method` matches.
- **Worked examples:**
  - `merchant="FreshBasket Mart"` only against `FreshBasket Mart`: $40 / 40 \times 100 = 100.00$.
  - `amount=2000.00` only against `1987.45` (within 5%): $24 / 30 \times 100 = 80.00$.
  - `merchant="MetroLink Transit"`, `amount=9999.00` (conflict) against `250.00`: $(40 + 0) / (40 + 30) \times 100 = 57.14$.
  - `amount=499.00`, `payment_method="CARD"` (conflict on `UPI` tx): $(30 - 15) / (30 + 10) \times 100 = 37.50$ (excluded below `40.00`).
- **Thresholds & limits:** Minimum candidate score `TRANSACTION_MIN_MATCH_SCORE` (`40.00`) passes single/multi-field exact, approximate, and ±1–3 day matches while filtering out weak single-signal noise (4–7 day date-only `33.33`, weak fuzzy merchant `28–34`, conflicting `amount + payment_method` `37.50`). Maximum returned candidates `TRANSACTION_MAX_CANDIDATES` (`5`). Tie-breaking: `match_score DESC`, `transaction_date DESC`, `transaction.id ASC`.
- **Search batch integrity:** Each search generates a unique `srch_*` `search_reference`, marks earlier `CANDIDATE` rows `NOT_SELECTED`, and persists `TransactionCandidate` rows (`CANDIDATE` -> `SELECTED` / `NOT_SELECTED`) with a partial unique index ensuring at most one `SELECTED` candidate per conversation. Empty searches transition `TRANSACTION_SEARCH -> ISSUE_COLLECTION` so the customer can refine criteria.
- **Limitations:** Fuzzy matching uses `SequenceMatcher` + token overlap (no phonetic/semantic embeddings yet). `SQL_PREFILTER_LIMIT = 200` inspects only the 200 most recent transactions for an account (or within ±30 days when `transaction_date` is supplied without `merchant`/`description`), so accounts with > 200 newer transactions could miss older records searched without a date hint.

---

## 5. Voice & Text Interaction Pipeline

- **Push-to-talk voice input:** Uses browser `window.SpeechRecognition` / `window.webkitSpeechRecognition`. Captures final transcript, populates/submits via the standard REST turn endpoint, and keeps all state transitions identical to text input.
- **Spoken responses:** Uses `window.speechSynthesis` when enabled and supported, reading the backend-approved assistant message aloud with stop/replay controls.
- **Text fallback & error handling:** If `SpeechRecognition` is unavailable (e.g., unsupported browser) or raises `not-allowed`, `no-speech`, `audio-capture`, or `network` errors, the UI displays a clear non-blocking banner and keeps full text interaction functional.
- **Scope clarity:** This is sequential push-to-talk turn-based voice I/O, not full-duplex real-time audio streaming.

---

## 6. Persistence & Observability Model

Every meaningful action is recorded in SQLite via SQLAlchemy in the same transactional boundary or explicit audit logger:

- **Core Domain Tables:**
  - `synthetic_accounts`: Authorized demo customer profile and account metadata (masked card last-4 only).
  - `synthetic_transactions`: Merchant, normalized merchant, amount, currency, timestamp, status, masked instrument, category, reference code.
  - `conversations`: `id`, `session_token` / ownership key, `account_id`, `state`, `issue_category`, `selected_transaction_id`, `active_draft_version`, `created_at`, `updated_at`.
  - `messages`: `id`, `conversation_id`, `role` (`customer` | `assistant` | `system`), `input_mode` (`voice` | `text`), `content`, `created_at`.
  - `transaction_candidates`: `id`, `conversation_id`, `search_run_id`, `transaction_id`, `match_score`, `match_reasons_json`, `created_at`.
  - `dispute_drafts`: `id`, `conversation_id`, `version`, `transaction_id`, `issue_category`, `disputed_amount`, `explanation`, `content_hash`, `is_active`, `created_at`.
  - `confirmations`: `id`, `conversation_id`, `draft_id`, `draft_version`, `content_hash`, `confirmed_at`, `invalidated_at`.
  - `dispute_cases`: `id`, `case_number`, `conversation_id`, `account_id`, `transaction_id`, `draft_id`, `draft_version`, `idempotency_key` (unique), `status`, `created_at`.
- **Observability & Evaluation Tables:**
  - `workflow_events`: Chronological audit trail (`customer_message`, `agent_response`, `state_transition`, `transaction_search`, `transaction_selected`, `draft_prepared`, `confirmation_recorded`, `confirmation_invalidated`, `case_created`, `error`, `handoff`).
  - `model_calls`: `conversation_id`, `model_name`, `prompt_version`, `latency_ms`, `status`, `structured_output_json` (validated schema only, no hidden CoT), `error_message`, `created_at`.
  - `tool_executions`: `conversation_id`, `tool_name`, `input_json`, `output_summary_json`, `status`, `duration_ms`, `created_at`.
  - `handoffs`: `conversation_id`, `reason`, `trigger_source`, `summary`, `status`, `created_at`.
  - `evaluation_runs` & `evaluation_results`: Persisted test scenario evaluations comparing expected vs. actual state transitions, extractions, and safety invariants.

---

## 7. Security & Access Control Principles

1. **Session ownership & demo limitation:** Conversations are created with a cryptographically random `session_reference` (`sess_*`) bound server-side to the synthetic account `DEMO-ACCT-001`. Every conversation endpoint resolves the session through `ConversationService.get_owned_conversation`, verifying both `session_reference` and `account_id == DEMO-ACCT-001`. Note that `session_reference` is a demo session identifier, **not** production authentication (no JWT/OAuth/identity provider is used in this simulation).
2. **Public role restriction:** Public `POST /api/v1/conversations/{session_reference}/messages` accepts only `role="customer"`, rejecting `"assistant"` or `"system"` impersonation with `422` (`DISALLOWED_MESSAGE_ROLE`) and recording `VALIDATION_FAILED`.
3. **Untrusted client inputs:** Frontend-supplied account IDs, workflow states, match scores, draft summaries, or arbitrary transaction IDs are never trusted as authoritative. Public responses omit internal `account_id` and `conversation_id` foreign keys.
4. **Secret hygiene:** `GEMINI_API_KEY` (when introduced in later milestones) is loaded only on the backend from environment variables, never logged, and never serialized to API responses or frontend bundles. Settings displayed in the Operations Console show masked/boolean configuration status only.
