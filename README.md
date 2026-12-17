# DisputeLine (`disputeline-ai`)

**DisputeLine** is a voice-first AI banking dispute intake and operations platform built as an end-to-end, observable simulation using synthetic banking data.

> **Simulation Notice:** DisputeLine is strictly a simulation. It never connects to real banking systems, never processes real financial transactions, and never collects real credentials (OTPs, PINs, CVVs, passwords, or full card numbers).

---

## Product Overview

A customer can explain a payment problem using push-to-talk voice or text input. DisputeLine:

1. Interprets the customer's issue and extracts structured dispute details.
2. Asks targeted follow-up questions when required information is missing or ambiguous.
3. Searches a synthetic banking transaction database scoped strictly to the session's authorized synthetic account (supporting approximate amount and date matching).
4. Presents real matching transaction records and requires explicit customer selection.
5. Collects the customer's dispute explanation and prepares a versioned structured dispute draft.
6. Displays the draft for review and requires explicit confirmation bound to the exact current draft version.
7. Creates an idempotent simulated dispute case only after valid confirmation.
8. Persists all messages, workflow state transitions, model calls, tool executions, errors, handoffs, and case records for inspection in an internal **Operations Console**.

---

## Locked Technology Stack

| Layer | Technology |
| --- | --- |
| **Frontend** | React, TypeScript, Vite, Tailwind CSS, Lucide icons, Fetch API |
| **Backend** | Python 3.11, FastAPI, Pydantic, SQLAlchemy, SQLite, Pytest |
| **AI** | Google Gemini API (backend-only, Pydantic-validated structured outputs, model configurable via environment variables) |
| **Voice** | Browser `SpeechRecognition` (push-to-talk input), Browser `SpeechSynthesis` (spoken responses), text input fallback |
| **Dev Environment** | Windows, PowerShell-compatible workflows |

> **Voice Scope Note:** Voice interaction uses browser-native push-to-talk `SpeechRecognition` and `SpeechSynthesis` with explicit text fallback and graceful handling of unsupported browsers or microphone errors. It is **not** full-duplex real-time voice streaming.

---

## Monorepo Structure

```text
disputeline-ai/
├── frontend/          # React + TypeScript + Vite + Tailwind CSS client (Customer Portal & Operations Console)
├── backend/           # Python + FastAPI + SQLAlchemy + Pydantic backend, Gemini integration, SQLite DB, Pytest suite
├── docs/              # Architecture, design decisions, incremental build plan, and acceptance criteria
├── screenshots/       # Verified UI and Operations Console screenshots captured during milestones
├── demo/              # Curated synthetic scenarios, demo walkthrough scripts, and reproducible sample payloads
├── .gitignore         # Root ignore rules for Python, Node/Vite, SQLite databases, and environment secrets
└── README.md          # Project overview and setup guide
```

---

## Core Architectural Guarantees

- **Backend owns business logic:** Gemini interprets natural language, extracts fields, classifies issues, and suggests conversational next actions; the FastAPI backend owns state transitions, validation, transaction lookups, draft versioning, confirmation checks, idempotent case creation, and persistence.
- **Transaction integrity:** Searches are restricted to the active session's authorized synthetic account using real database records. Multiple matches require explicit selection, and the backend verifies that any selected transaction ID was actually returned in that conversation's search results. Match scores are never treated as proof of fraud.
- **Confirmation integrity:** Cases are never created without explicit confirmation tied to the exact current draft version. Any material edit invalidates prior confirmation. Case creation is idempotent to prevent duplicates.
- **Observability without fabrication:** All operational metrics, timelines, failures, handoffs, and evaluations come exclusively from persisted backend records. Hidden model chain-of-thought is never displayed.
- **Security by design:** API keys remain strictly on the backend. Never request or store OTPs, UPI/ATM PINs, CVVs, passwords, or full card numbers.

---

## Documentation

- [Architecture](docs/architecture.md) — System boundaries, proposed module tree, state machine, data model, and observability pipeline.
- [Design Decisions](docs/design-decisions.md) — Key engineering trade-offs, invariants, and deferred milestone decisions.
- [Build Plan](docs/build-plan.md) — Incremental, verifiable milestone plan.
- [Acceptance Criteria](docs/acceptance-criteria.md) — End-to-end functional, security, and operational verification checklist.

---

## Backend Setup & Commands (Milestone 1 — Windows PowerShell)

All commands below assume you are in the `backend\` directory (`cd backend`) using Windows PowerShell. Use the virtual environment's Python executable (`.\.venv\Scripts\python.exe`) rather than bare `python` or `pip`.

### 1. Create Virtual Environment & Install Dependencies

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Environment Configuration

Copy the documented example file if you want local overrides (safe defaults work out of the box):

```powershell
Copy-Item .env.example .env
```

Configuration variables supported in `backend/.env`:
- `APP_NAME` (default: `disputeline-api`)
- `APP_ENV` (default: `development`)
- `DATABASE_URL` (default: `sqlite:///./data/disputeline.db`, resolved under `backend/data/`)
- `FRONTEND_ORIGIN` (default: `http://localhost:5173`)
- `GEMINI_API_KEY` (optional backend-only Google Gemini API key; leave blank to run deterministic endpoints without AI)
- `GEMINI_MODEL` (default: `gemini-2.5-flash`)
- `GEMINI_TIMEOUT_SECONDS` (default: `15.0`)
- `ORCHESTRATION_LEASE_SECONDS` (default: `30.0`)
- `CONFIRMATION_TTL_SECONDS` (default: `900.0`)
- `OPS_API_KEY` (optional backend-only Bearer API key for `/api/v1/ops/*`; unset fails closed with `503 OPS_NOT_CONFIGURED`)

To set `GEMINI_API_KEY` in the current PowerShell session without modifying committed files:

```powershell
$env:GEMINI_API_KEY = "your-gemini-api-key"
```

### 3. Initialize Database & Seed Synthetic Data

Database initialization creates missing tables non-destructively (it never drops or resets existing records):

```powershell
.\.venv\Scripts\python.exe -m app.core.database
.\.venv\Scripts\python.exe -m app.seed.seed_demo_data
```

### 4. Start the FastAPI Server

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Verify health endpoints:
- `GET http://127.0.0.1:8000/health`
- `GET http://127.0.0.1:8000/health/db`
- OpenAPI docs: `http://127.0.0.1:8000/docs`

### 5. Conversation Engine API Examples (Milestone 2)

> Note: `session_reference` is a demo session identifier bound server-side to `DEMO-ACCT-001`, not production authentication. No AI responses are generated in Milestone 2.

```powershell
# 1. Start a new conversation (initial state: GREETING)
$conv = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations"
$conv | ConvertTo-Json

# 2. Submit a customer message (transitions GREETING -> ISSUE_COLLECTION)
$body = @{ role = "customer"; content = "I was charged twice at UrbanBite Kitchen." } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/messages" -ContentType "application/json" -Body $body | ConvertTo-Json

# 3. Inspect conversation state and chronological message history
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)" | ConvertTo-Json
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/messages?limit=50&offset=0" | ConvertTo-Json
```

Example `POST /api/v1/conversations` response (`201 Created`):

```json
{
  "id": 1,
  "session_reference": "sess_example_opaque_token",
  "current_state": "GREETING",
  "status": "ACTIVE",
  "created_at": "2026-12-16T07:00:00Z",
  "updated_at": "2026-12-16T07:00:00Z"
}
```

Example `POST /api/v1/conversations/{session_reference}/messages` response (`201 Created`):

```json
{
  "id": 1,
  "role": "customer",
  "content": "I was charged twice at UrbanBite Kitchen.",
  "created_at": "2026-12-16T07:00:05Z"
}
```

### 6. Transaction Discovery & Selection API Examples (Milestone 3)

> Note: Search and selection operate deterministically against `DEMO-ACCT-001` synthetic transactions. No Gemini/LLM extraction is enabled yet.

```powershell
# Assuming $conv was created above and at least one customer message moved it to ISSUE_COLLECTION:

# 1. Search matching transactions (approximate amount, fuzzy merchant, +/- 7 days supported)
$searchBody = @{ merchant = "UrbanBite Kitchen"; amount = "640.00"; payment_method = "UPI" } | ConvertTo-Json
$search = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/transactions/search" -ContentType "application/json" -Body $searchBody
$search | ConvertTo-Json -Depth 4

# 2. Select one returned candidate from the active search_reference batch
$selectBody = @{
    search_reference = $search.search_reference
    candidate_id = $search.candidates[0].candidate_id
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/transactions/select" -ContentType "application/json" -Body $selectBody | ConvertTo-Json -Depth 4
```

### 7. Gemini Language Understanding API Example (Milestone 4)

> Note: Gemini acts strictly as a structured language interpreter (`POST /api/v1/conversations/{session_reference}/interpret`). It never queries the database, mutates conversation state, selects transactions, or creates dispute cases. Confidence indicators represent language interpretation certainty only.

```powershell
# Assuming $conv and a persisted customer message ($msg.id) exist and GEMINI_API_KEY is set:
$interpretBody = @{ message_id = $msg.id } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/interpret" -ContentType "application/json" -Body $interpretBody | ConvertTo-Json -Depth 5
```

### 8. Multi-Turn Orchestration, Drafts, Explicit Confirmation & Simulated Case API (Milestones 5–7)

> Note: `POST /api/v1/conversations/{session_reference}/process` orchestrates Gemini understanding, context/explanation merging, clarification, transaction search, draft preparation (`DRAFT_PREPARED`), and conversational draft updates (`DRAFT_UPDATED`). Simulated dispute cases (`dispute_cases`, `is_simulated=true`) are created **exclusively** through explicit two-step confirmation (`/confirmation` -> `/confirmation/confirm`), never through `/process` or real banking rails.

```powershell
# 1. Persist customer message (Turn 1: incomplete details)
$msg1 = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/messages" -ContentType "application/json" -Body '{"role":"customer","content":"My payment failed but money was deducted."}'

# 2. Orchestrate Turn 1 -> returns CLARIFICATION_REQUIRED and persists assistant question
$proc1 = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/process" -ContentType "application/json" -Body (@{ message_id = $msg1.id } | ConvertTo-Json)
$proc1 | ConvertTo-Json -Depth 5

# 3. Persist Turn 2 with missing details -> merges context and triggers deterministic search
$msg2 = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/messages" -ContentType "application/json" -Body '{"role":"customer","content":"It was 640 at UrbanBite Kitchen via UPI."}'
$proc2 = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/process" -ContentType "application/json" -Body (@{ message_id = $msg2.id } | ConvertTo-Json)
$proc2 | ConvertTo-Json -Depth 5

# 4. After candidate selection -> submit explanation via /messages + /process, retrieve/patch draft, then confirm:
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/explanation-status" | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/draft" | ConvertTo-Json -Depth 5
$patchBody = '{"expected_version":1,"requested_resolution":"Reverse the duplicate charge","merchant_contacted":true}'
Invoke-RestMethod -Method Patch -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/draft" -ContentType "application/json" -Body $patchBody | ConvertTo-Json -Depth 5

# 5. Request confirmation intent, explicitly confirm to create a simulated case, or cancel:
$intent = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/confirmation"
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/confirmation/confirm" -ContentType "application/json" -Body (@{ confirmation_reference = $intent.confirmation_reference } | ConvertTo-Json) | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/api/v1/conversations/$($conv.session_reference)/case" | ConvertTo-Json -Depth 5
```

### 9. Read-Only Operations Console API (Milestone 8)

> Note: All `/api/v1/ops/*` endpoints are strictly read-only (`GET` only) and fail closed (`503 OPS_NOT_CONFIGURED`) unless `OPS_API_KEY` is configured on the backend. This shared Bearer API key is a development-stage access gate, not enterprise IAM/SSO/RBAC. Responses never expose `OPS_API_KEY`, `GEMINI_API_KEY`, raw `confirmation_reference` tokens, SHA-256 `reference_hash`, `lease_token`, or raw orchestration payloads.

```powershell
# Set OPS_API_KEY in the current backend shell session before starting Uvicorn:
$env:OPS_API_KEY = "replace-with-local-dev-ops-key"
$opsHeaders = @{ Authorization = "Bearer $env:OPS_API_KEY" }

# Dashboard metrics, filtered cases, conversation list/detail, events, and processing records:
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/api/v1/ops/dashboard" -Headers $opsHeaders | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/api/v1/ops/cases?limit=20&offset=0" -Headers $opsHeaders | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/api/v1/ops/conversations?limit=20&offset=0" -Headers $opsHeaders | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8000/api/v1/ops/processing?limit=50&offset=0" -Headers $opsHeaders | ConvertTo-Json -Depth 5
```

### 10. Run Backend Tests

Tests run against isolated SQLite databases and do not modify `backend/data/disputeline.db`:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

---

## Frontend Setup & Operations Console Foundation (Milestone 9 — Windows PowerShell)

All commands below assume you are in `frontend\` (`cd frontend`) using Windows PowerShell. Notice `npm.cmd` is used to avoid PowerShell script execution-policy issues.

### 1. Install Dependencies & Configure Backend URL

```powershell
npm.cmd install
Copy-Item .env.example .env.local
```

- `VITE_API_BASE_URL` (default: `http://127.0.0.1:8000`) — URL of the running FastAPI backend.
- **Security invariant:** Never store `OPS_API_KEY` or `GEMINI_API_KEY` in any `VITE_*` variable. Operators enter `OPS_API_KEY` on `/ops/login`, where it is validated live against `GET /api/v1/ops/dashboard` and kept in React `useState` memory only (clearing on reload or logout).

### 2. Start Development Server, Typecheck, Lint, Test & Build

```powershell
# Ensure backend runs with $env:OPS_API_KEY configured and FRONTEND_ORIGIN matching Vite dev URL (http://localhost:5173):
npm.cmd run dev
npm.cmd run typecheck
npm.cmd run lint
npm.cmd run test
npm.cmd run build
```

- **Routes:**
  - `/` — Customer Portal placeholder (preserved separate from Operations Console).
  - `/ops/login` — Operations API-key authentication screen.
  - `/ops/overview` — Live protected Operations Overview dashboard (`GET /api/v1/ops/dashboard`).
  - `/ops/cases` & `/ops/cases/:caseReference` — Read-only simulated Dispute Cases list (filters, sorting, `limit`/`offset` pagination) and detailed Case Inspection (`GET /api/v1/ops/cases`, `GET /api/v1/ops/cases/{case_reference}`).
  - `/ops/conversations` & `/ops/conversations/:conversationId` — Read-only Conversations ledger (state/session/date filters, sorting, `limit`/`offset` pagination) and full Conversation Journey Inspection (chronological timeline, transaction discovery batches, AI processing records, extracted context & provenance, draft revisions, confirmations, linked case link, and filterable agent events via `GET /api/v1/ops/conversations`, `GET /api/v1/ops/conversations/{conversation_id}`, and `GET /api/v1/ops/conversations/{conversation_id}/events`).
  - `/ops/activity`, `/ops/processing` — Protected read-only views showing clearly labelled coming-soon state until their UI milestones.

---

## Local Environment Notes (Windows)

Verified host environment notes for Windows PowerShell:
- **Python:** Invoked via `py` (`Python 3.11.6`), as bare `python` may resolve to the Windows Store App Execution Alias if enabled. Backend virtual environments use `backend/.venv/Scripts/python.exe`.
- **Node.js / npm:** Node `v24.12.0` and npm `11.7.0`. If PowerShell's execution policy blocks `npm.ps1`, run `npm.cmd` in PowerShell or configure `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
