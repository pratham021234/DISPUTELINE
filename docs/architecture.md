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
│   │   ├── main.py                 # FastAPI app entry point, CORS, router registration
│   │   ├── config.py               # Environment-driven settings (Gemini model, DB URL, tolerances)
│   │   ├── db/
│   │   │   ├── base.py             # SQLAlchemy engine, session lifecycle, Base metadata
│   │   │   ├── models.py           # ORM models (accounts, transactions, conversations, events, drafts, cases, evals)
│   │   │   └── seed.py             # Deterministic synthetic banking data seeder
│   │   ├── schemas/                # Pydantic request/response & LLM structured output schemas
│   │   ├── services/
│   │   │   ├── orchestrator.py     # Backend-owned state machine & turn coordinator
│   │   │   ├── gemini_client.py    # Gemini API adapter with Pydantic parsing & failure logging
│   │   │   ├── transaction_service.py # Scoped approximate search & candidate validation
│   │   │   ├── draft_service.py    # Structured draft creation, versioning, material change detection
│   │   │   ├── case_service.py     # Explicit confirmation gate & idempotent case creation
│   │   │   ├── observability.py    # Event, tool execution, model call, and handoff persistence
│   │   │   └── evaluation.py       # Offline/replay evaluation runner against persisted scenarios
│   │   └── api/
│   │       ├── customer.py         # Customer intake endpoints (sessions, turns, select tx, confirm, cancel)
│   │       └── ops.py              # Operations Console endpoints (overview, conversations, cases, quality, failures, eval, settings)
│   ├── tests/                      # Pytest unit, state-machine, integrity, and API integration tests
│   ├── pyproject.toml / requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── api/                    # Typed Fetch API client & shared TypeScript contracts
│   │   ├── hooks/                  # useSpeechRecognition, useSpeechSynthesis, polling/session hooks
│   │   ├── components/             # Reusable banking UI, transcript, candidate cards, draft review, ops tables
│   │   ├── pages/
│   │   │   ├── customer/           # Customer Portal flow
│   │   │   └── ops/                # Operations Console views (Overview, Conversations, Detail, Cases, Quality, Failures, Eval, Settings)
│   │   ├── App.tsx
│   │   └── main.tsx
│   ├── index.html
│   ├── package.json
│   └── tsconfig.json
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

The backend is the single source of truth for conversation state. Gemini never mutates state directly; it returns a structured interpretation (`intent`, `extracted_entities`, `issue_category`, `missing_fields`, `suggested_response`, `handoff_recommended`), which the orchestrator validates against the current state before transitioning.

```mermaid
stateDiagram-v2
    [*] --> INTAKE_STARTED
    INTAKE_STARTED --> COLLECTING_DETAILS: Customer describes issue (missing search criteria)
    INTAKE_STARTED --> CANDIDATE_SELECTION: Sufficient criteria & matches found
    COLLECTING_DETAILS --> COLLECTING_DETAILS: Follow-up needed / no match yet (refine query)
    COLLECTING_DETAILS --> CANDIDATE_SELECTION: Backend search returns candidates
    CANDIDATE_SELECTION --> COLLECTING_DETAILS: Customer rejects matches / refines search
    CANDIDATE_SELECTION --> COLLECTING_EXPLANATION: Customer selects verified candidate ID
    COLLECTING_EXPLANATION --> DRAFT_READY: Required explanation collected & draft built
    DRAFT_READY --> DRAFT_READY: Material draft edit (bumps version, clears confirmation)
    DRAFT_READY --> CONFIRMED: Explicit confirmation matching current draft version
    CONFIRMED --> CASE_CREATED: Idempotent case creation succeeds
    INTAKE_STARTED --> HANDOFF_REQUIRED: Unsupported request / repeated failure / user requests human
    COLLECTING_DETAILS --> HANDOFF_REQUIRED: Repeated search/model failure or escalation trigger
    CANDIDATE_SELECTION --> HANDOFF_REQUIRED: Escalation trigger
    COLLECTING_EXPLANATION --> HANDOFF_REQUIRED: Escalation trigger
    DRAFT_READY --> CANCELLED: Customer cancels dispute
    COLLECTING_DETAILS --> CANCELLED: Customer cancels dispute
    CANDIDATE_SELECTION --> CANCELLED: Customer cancels dispute
```

### State Invariants

1. **No skipping to case creation:** `CASE_CREATED` is reachable only from `CONFIRMED`, which itself requires an explicit confirmation action referencing the exact active `draft_version` (and material content hash) in `DRAFT_READY`.
2. **Candidate validation:** Transitioning out of `CANDIDATE_SELECTION` requires `selected_transaction_id` to exist in the persisted `transaction_candidates` table for that `conversation_id` and belong to that conversation's authorized `account_id`.
3. **Material change invalidation:** Any update to dispute category, selected transaction, disputed amount, or customer explanation increments `draft_version`, updates `content_hash`, invalidates any prior confirmation record, and returns the state to `DRAFT_READY`.
4. **Sensitive data guard:** Input sanitization and policy checks reject or redact accidental sensitive patterns and ensure prompts never solicit OTPs, PINs, CVVs, passwords, or full card numbers.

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

1. **Session ownership enforcement:** Every customer endpoint verifies that the caller's session token owns the referenced `conversation_id` and derives `account_id` solely from the server-side conversation record.
2. **Untrusted client inputs:** Frontend-supplied workflow states, match scores, draft summaries, or arbitrary transaction IDs are never trusted as authoritative.
3. **Secret hygiene:** `GEMINI_API_KEY` is loaded only on the backend from environment variables, never logged, and never serialized to API responses or frontend bundles. Settings displayed in the Operations Console show masked/boolean configuration status only.
