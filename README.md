# BillingStream AI — Automated Invoice Ingestion & Financial Control

[![Live Demo](https://img.shields.io/badge/Live_Demo-billing--stream.vercel.app-2563EB?style=flat&logo=vercel&logoColor=white)](https://billing-stream.vercel.app)
[![API Docs](https://img.shields.io/badge/Swagger_API-Render-46E3B7?style=flat&logo=fastapi&logoColor=black)](https://billing-stream-api.onrender.com/docs)
[![CI](https://github.com/GuyC21/mailToExcelAutomation/actions/workflows/ci.yml/badge.svg)](https://github.com/GuyC21/mailToExcelAutomation/actions/workflows/ci.yml)
![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.111-009688?logo=fastapi&logoColor=white)
![React 19](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![PostgreSQL 15](https://img.shields.io/badge/PostgreSQL-15-4169E1?logo=postgresql&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

**BillingStream AI** is a full-stack financial automation platform that ingests supplier emails containing Hebrew reconciliation forms and invoices, transcribes structured billing data using multimodal LLMs, deterministically audits every line item and VAT calculation in code, maintains an authoritative PostgreSQL audit ledger, and projects validated records into a locked, RTL-formatted Excel master workbook (`BillingStream_Master.xlsx`).

> [!TIP]
> **Try the Live Demo in 10 Seconds (No Signup or API Key Needed):**
> Open **[https://billing-stream.vercel.app](https://billing-stream.vercel.app)** and click **"כניסה מהירה כמשתמש דמו"** (*One-Click Demo Visitor Login*). Browse real Hebrew invoices, deterministic validation warnings, prompt versions, and the live Excel ledger immediately — or upload any sample PDF from [`data/samples/`](data/samples) in `/sandbox` at zero token cost.

## Product Tour

| Financial Control Dashboard (`/dashboard`) | Email Simulator & Live RTL Excel Ledger (`/sandbox`) |
|---|---|
| ![Financial Dashboard](docs/screenshots/dashboard-overview.png) | ![Sandbox and Live Excel Ledger](docs/screenshots/sandbox-excel-ledger.png) |
| *Currency-isolated operational KPIs, supplier rankings, validation distribution, and 1-click `.xlsx` export.* | *End-to-end email/file ingestion simulator paired with a live preview of the DB-stamped RTL master workbook.* |

<details>
<summary><strong>Prompt Versioning & Hardcoded System Envelope (<code>/prompts</code>)</strong></summary>

![Prompt Management and System Envelope](docs/screenshots/prompt-versioning.png)
*Immutable business prompt history editable by finance operators while JSON schema, verbatim transcription rules, and prompt-injection guards stay locked in engineering's System Envelope.*
</details>

## Key Capabilities

- **Multi-Format Inbound Email Pipeline** — Idempotent, size-bounded webhook ingestion (`multipart/form-data`, base64 JSON, and raw `.eml`) with automated attachment filtering and duplicate-delivery protection.
- **System Envelope + Deterministic Financial Validation** — Hardcoded JSON schema and anti-hallucination envelope separated from finance-editable business prompts; LLMs transcribe amounts verbatim while deterministic rules catch arithmetic, VAT, and missing-field errors.
- **Strict Separation of Interactive UI vs. Production Webhooks** — Interactive Sandbox and Regression runs execute exclusively with ephemeral browser-session **BYOK** (`sessionStorage`) or offline `MockProvider`, while automated inbound webhooks use the server-side fallback chain (`Gemini` → `OpenAI` → `Mock`).
- **Atomic RTL Excel Projection** — Database-authoritative workbook sync (`מסמכים` and `שורות חיוב` sheets) with file-lock retry persistence, database-identity stamping, automatic archiving of orphan/legacy workbooks, and formula-injection protection.
- **Prompt Regression Suite & A/B Diffing** — Field-typed scoring (Levenshtein text, exact identifiers, tolerance-bounded money, greedy line-item matching), persisted run history, side-by-side A/B prompt comparisons, and a UI ground-truth labeling workflow (`תיוג`).
- **Fail-Closed Zero-Trust Access Control** — Endpoints return HTTP `503` when unconfigured; interactive Backoffice routes enforce verified Supabase JWTs with admin approval (`PENDING` → `APPROVED` / `REJECTED` / `SUSPENDED`) and RBAC, while headless scripts/webhooks authenticate via dedicated API tokens.

## System Architecture

```mermaid
flowchart LR
    subgraph Client["Interactive Backoffice UI (React 19 + Vite, Hebrew RTL)"]
        User["Finance / Admin User"]
        BYOK["Browser sessionStorage BYOK or MockProvider"]
    end

    subgraph External["Automated Mail & Headless Callers"]
        Webhook["Inbound Email Webhook / Swagger / CLI"]
    end

    subgraph Gate["Fail-Closed Auth Boundary (HTTP 503 if unconfigured)"]
        SupabaseAuth["Supabase JWT + Admin Approval RBAC"]
        TokenAuth["X-Inbound-Token / X-API-Key"]
    end

    subgraph Core["FastAPI Domain & AI Pipeline"]
        Sandbox["Sandbox & Regression (BYOK / Mock only)"]
        Ingest["Email Ingestion (Server Gemini -> OpenAI -> Mock)"]
        Envelope["System Envelope + Business Prompt"]
        Validator["Deterministic Business-Rules Validator"]
    end

    subgraph Storage["Authoritative Ledger & Projections"]
        PG["PostgreSQL 15 (Audit Trail & Run History)"]
        Excel["Locked Atomic RTL Excel (BillingStream_Master.xlsx)"]
        Suite["Regression Suite & Labeling (data/regression_suite)"]
    end

    User --> SupabaseAuth
    BYOK --> Sandbox
    SupabaseAuth --> Sandbox
    Webhook --> TokenAuth
    TokenAuth --> Ingest
    Sandbox --> Envelope
    Ingest --> Envelope
    Envelope --> Validator
    Validator --> PG
    PG --> Excel
    Suite --> Sandbox
```

## Quick Start

> [!IMPORTANT]
> **Fail-Closed Security Policy:** All Backoffice and webhook endpoints intentionally **fail closed with HTTP `503`** until authentication is configured in `.env`. Copying `.env.example` directly leaves auth keys empty by design so unconfigured instances never expose data or fallback silently to insecure defaults.

Ensure you have Docker and Docker Compose installed, then clone the repository and choose one of the two startup configurations below:

### Option 1 — Full Stack with Backoffice UI (Recommended)

Use this mode to run the complete React Backoffice UI (`/dashboard`, `/sandbox`, `/review`, `/prompts`, `/regression`, `/labeling`, `/settings`, `/admin/users`) alongside the FastAPI backend and PostgreSQL.

1. Create `.env` from the template:
   ```bash
   cp .env.example .env
   ```
2. Populate your Supabase project credentials in `.env`:
   ```env
   SUPABASE_URL=https://your-project-ref.supabase.co
   SUPABASE_ANON_KEY=your-supabase-anon-key
   SUPABASE_JWT_SECRET=your-supabase-jwt-secret
   SUPABASE_SERVICE_ROLE_KEY=your-supabase-service-role-key
   INITIAL_ADMIN_EMAIL=admin@billingstream.local
   ```
   *(Server LLM keys `GEMINI_API_KEY` / `OPENAI_API_KEY` are **not** required for UI evaluation: Sandbox and Regression run cleanly in offline `Mock` mode or with ephemeral browser-session BYOK keys. Server LLM keys apply only to real automated inbound-email webhooks.)*
3. Start the stack:
   ```bash
   docker compose up --build
   ```

### Option 2 — Headless API & Inbound Webhook Evaluation (No Supabase Required)

Use this mode to evaluate the FastAPI endpoints, Swagger docs, and email ingestion pipeline without setting up a Supabase project.

1. Create `.env` from the template and configure a local API key (and optional webhook token):
   ```bash
   cp .env.example .env
   ```
   ```env
   BACKOFFICE_API_KEY=local-eval-secret
   INBOUND_EMAIL_TOKEN=local-webhook-secret
   ```
   *(Note: `BACKOFFICE_API_KEY` is intentionally scoped to headless server/API calls and real email webhook triggering — the interactive React Backoffice UI requires Supabase Auth.)*
2. Start the stack:
   ```bash
   docker compose up --build
   ```
3. Call protected endpoints or Swagger using header `X-API-Key: local-eval-secret` (and `X-Inbound-Token: local-webhook-secret` for `/api/email/inbound*`).

### Live Demo Access (Recruiters & Visitors)

New user registrations are intentionally gated behind administrator approval (`PENDING` → `APPROVED`). To let recruiters and reviewers test the live application immediately without exposing admin access or credentials in frontend JavaScript, BillingStream supports a **server-brokered Demo Visitor Login**:

- **How to use**: Open **[https://billing-stream.vercel.app/login](https://billing-stream.vercel.app/login)** and click **"כניסה מהירה כמשתמש דמו"** (or use the fallback switch button on `/pending-approval`).
- **Zero Client Secrets**: No demo email or password is ever embedded in `VITE_*` variables, `frontend/dist/`, Git, or this `README`. The backend endpoint `POST /api/auth/demo-login` (protected by IP-only + global sliding-window rate limiters) brokers a standard Supabase `role = USER` session strictly from server-side environment variables (`DEMO_LOGIN_ENABLED=true`, `DEMO_USER_EMAIL`, `DEMO_USER_PASSWORD`, `DEMO_USER_FULL_NAME`), and automatically restores credentials if tampered with.
- **Scoped Demo Permissions**:

| Module | Demo Visitor Access |
|---|---|
| **Sandbox** (`/sandbox`) | **Full Interactive** — upload PDFs/images, simulate emails, and test Mock or ephemeral browser-session BYOK keys |
| **Dashboard** (`/dashboard`) | **Full Read** — inspect operational/test KPIs, charts, Excel preview, and download `BillingStream_Master.xlsx` (`POST /api/excel/sync` locked) |
| **Review** (`/review`) | **Scoped Interactive** — edit, re-validate, and delete your own Sandbox uploads; curated showcase documents are visible & locked (`403`) |
| **Prompts** (`/prompts`) | **View-Only** — browse all prompt versions and inspect the full System Envelope; Create, Enhance, Activate & Delete are visible & locked (`403`) |
| **Regression** (`/regression`) | **View-Only** — browse Run History and run interactive A/B Comparisons; triggering live runs & deleting history are visible & locked (`403`) |
| **Labeling** (`/labeling`) | **View-Only** — inspect Ground-Truth cases and side-by-side PDFs; saving/overwriting cases is visible & locked (`403`) |
| **Settings** (`/settings`) | **View-Only** — inspect account settings; changing password & deleting user/data are visible & locked (`403`) |
| **Admin** (`/admin/users`) | **Hidden & Blocked (`403`)** — restricted exclusively to `role = ADMIN` |

### Accessing the Services
- **Live Production UI (Vercel):** [https://billing-stream.vercel.app](https://billing-stream.vercel.app)
- **Live Backend API (Swagger Docs on Render):** [https://billing-stream-api.onrender.com/docs](https://billing-stream-api.onrender.com/docs) *(Note: free-tier container may take ~30s on initial cold wake-up)*
- **Local Frontend (Docker / Vite):** [http://localhost:5173](http://localhost:5173)
- **Local Backend API (Swagger Docs):** [http://localhost:8000/docs](http://localhost:8000/docs)
- **Local Database:** `localhost:5432` (User: `postgres`, Password: `postgres`, DB: `billingstream`)

## Project Structure
- `/backend`: FastAPI Python server (LLM integration, deterministic validation, Excel projection, API routes).
- `/frontend`: React + Vite + Tailwind CSS (RTL layout for Hebrew).
- `/docs/screenshots`: UI showcase screenshots embedded in documentation.
- `/data`: Mounted volume for storing generated workbooks, sample forms, and regression cases.
  - `/data/samples`: 5 sample Hebrew PDF settlement forms (2 valid layouts + 3 distinct arithmetic/VAT/missing-field defects) and a multi-attachment `.eml` payload for sandbox testing.
  - `/data/regression_suite`: All 5 canonical ground-truth JSON + PDF pairs (`MadiFarm1`, `shl_valid`, `CleanTech`, `AB_Mizug`, `Shefa_Catering`) mirrored in `backend/seed_data/regression_suite/`.

## Ingestion & Validation Pipeline

```
Inbound email (webhook)  ─┐
Sandbox upload            ─┴─► store file ─► AI extraction ─► business validation ─► DB audit row ─► Excel
                                             (envelope +        (math, VAT, missing
                                              provider chain)    fields – deterministic)
```

### Inbound email endpoints
No real mailbox is monitored. Instead, any mail provider (or the Backoffice simulator) POSTs the email:

| Endpoint | Format |
|---|---|
| `POST /api/email/inbound` | `multipart/form-data` – `from`, `to`, `subject`, `text`, `headers`, `attachments[]` (SendGrid Inbound Parse style) |
| `POST /api/email/inbound/json` | JSON with base64 attachments (Postmark / Mailgun style) |
| `POST /api/email/inbound/eml` | A raw `.eml` file – the exact message as stored by a mail server |

Every PDF / image attachment is processed; other attachments are reported as `SKIPPED`.
Set `INBOUND_EMAIL_TOKEN` (or `BACKOFFICE_API_KEY`) to authenticate webhook callers via `X-Inbound-Token` (or `X-API-Key`).

- **Idempotent** – mail providers retry webhooks. Each (delivery, attachment) pair creates at most one
  record: the delivery is identified by its `Message-ID` (or, without one, by a digest of the sender's
  content), and a UNIQUE key in `processed_attachments` makes this hold even for concurrent retries.
  A replay returns the original result with `duplicate: true`.
- **Bounded** – requests are capped while streaming (`MAX_REQUEST_MB`, default 60 → HTTP 413), each
  document at `MAX_UPLOAD_MB` (default 15; an oversized email attachment is reported as `SKIPPED`),
  and at most `MAX_EMAIL_ATTACHMENTS` (20) files per email.

### Design decisions
- **System envelope vs. business prompt** – the finance team edits only business instructions in the Backoffice. The JSON contract, faithful-transcription rules and prompt-injection guard live in a hardcoded envelope (`services/extraction/system_envelope.py`). The "technical view" in the UI is built by the same function, so it shows exactly what the model receives.
- **The LLM transcribes, code judges** – the model is instructed to copy amounts *as printed* and never fix them. Arithmetic (quantity × price, lines vs. subtotal, VAT, total) and required fields are checked deterministically in `services/validation/business_rules.py`, so a model can never "helpfully" hide a supplier's error.
- **Failures are visible, never swallowed** – every document gets a row in the main Excel sheet, colour-coded `תקין` / `דורש בדיקה` / `חילוץ נכשל`, with the reasons in Hebrew. The DB keeps the full audit trail (raw model answer, every provider attempt, prompt version).
- **Fallback chain** – Gemini models in order (`GEMINI_MODELS`, next model on quota/unavailable errors) → OpenAI if a key is set → recorded as `EXTRACTION_FAILED`. With no API key at all, a clearly labelled `mock` engine is used.
- **Excel safety** – writes are locked and atomic. If the workbook is open in Excel, rows stay pending in the DB and are flushed on the next ingestion, on startup, or via `POST /api/excel/sync`.

### Excel source of truth (`data/BillingStream_Master.xlsx`, RTL)
- **מסמכים** – one row per document: status, issues, email sender/subject, supplier, document number/date, billing period, subtotal, VAT, total, extraction engine, prompt version.
- **שורות חיוב** – one row per charge line with a per-line calculation check.

The workbook is a projection of the database, and the database is authoritative (Review-page edits go
through it). Each workbook is stamped with the database's identity; before every sync the stamp is
checked, and a missing workbook, one with an older layout (archived as `*.legacy-<timestamp>.xlsx`) or
one that belongs to a different database (archived as `*.orphan-<timestamp>.xlsx` – e.g. a fresh clone
next to an old workbook) is replaced by a new one into which **every** record is replayed. Archived
files are never deleted. Text from emails / the model is always written as literal text, never as a
formula.

### Tests & CI
Automated CI (`.github/workflows/ci.yml`) runs on every push and pull request (`pytest`, `oxlint`, and `vite build`). Run locally:

```bash
cd backend && pip install -r requirements-dev.txt && python -m pytest -v
```
```bash
cd frontend && npm ci && npm run lint && npm run build
```

Offline backend suite (mock provider + SQLite): validation rules against hand-labelled transcriptions of the 5 sample forms, email parsing, provider fallback, the full email → Excel flow, auth/RBAC fail-closed checks, the regression scoring algorithm, the regression runner, and the ground-truth labeling service/API.

## Prompt Regression Testing & Ground-Truth Labeling

A prompt or model change can silently make extraction *worse* on documents it used to handle
correctly. The regression suite catches that: a fixed set of (document, hand-verified ground
truth) pairs is replayed through the real pipeline on demand, and every result is scored
0–100% against its ground truth.

```
data/regression_suite/
    shl_valid.pdf
    shl_valid_expected.json   ← ground truth, shaped like schemas.extraction.DocumentExtraction
    ...
```

### Two sides of one suite
| Concern | Module | Responsibility |
|---|---|---|
| **Run** | `backend/services/regression/runner.py` | Pairs every document with its `*_expected.json`, runs it with the **prompt under evaluation** (the active one, or any stored version – so a candidate is checked *before* activation) through one pinned provider (Gemini; OpenAI only if Gemini is not configured) via the same `DocumentExtractor` production ingestion uses, and scores each result. The report records the prompt, provider and model used. |
| **Score** | `backend/services/regression/scorer.py` | Compares one expected/actual pair field-by-field and returns a 0–100% report. |
| **Author ("תיוג")** | `backend/services/regression/labeling.py` | Writes a manually transcribed ground truth into the suite – the only way `data/regression_suite/` grows without a developer hand-writing JSON. |

### Scoring algorithm (`scorer.py`)
Every field is compared with a strategy matched to its type, not hardcoded per field name:

- **Text** (`supplier_name`, `description`, …) – Levenshtein similarity ratio (no third-party
  dependency), so a typo lowers the score instead of failing it outright.
- **Identifiers & currency** (`supplier_tax_id`, `document_number`, `currency`) – exact match after
  normalising case/whitespace (and ₪/NIS → ILS): a one-digit difference is a different entity.
- **Money** (`subtotal`, `total_amount`, `line_total`, …) – absolute tolerance only (default ±1, rounding
  noise); the relative band exists in `ScoringConfig` but is 0 by default, so 6,250 never passes for 6,300.
- **Percentages** (`vat_rate`) – a percentage-point tolerance.
- **Dates** – exact match (already ISO-normalised upstream by `schemas.extraction`).
- **`line_items`** – an unordered, possibly miscounted list. Every expected/actual pair is scored,
  then matched greedily best-first (an approximation of the Hungarian algorithm, without the
  dependency). Unmatched items become "missing" or "extra" and score 0 – the denominator, not
  just the numerator, is what penalises a wrong item count, so a perfect match on the wrong
  number of lines can never reach 100%.

The overall score is a configurable weighted blend of the header fields and `line_items`
(`ScoringConfig`); nothing here is a magic number buried in the algorithm. It is diagnostic, not a
correctness proof: a case **passes only if** it reaches the threshold (80) **and** no *critical* field
(`total_amount`, `supplier_tax_id`, `document_number`, `currency`) is wrong.

The run's headline accuracy counts a failed extraction as 0 and is shown next to **coverage** (share of
cases that produced an extraction) and the accuracy over extracted cases only, so a prompt that stops
answering hard documents can't look like an improvement.

### Run History & A/B Comparison – `/regression`
Every `POST /run` is persisted as one `RegressionRun` row (`backend/models/regression.py`) – a plain
snapshot of the report above, written once and never recomputed, so refreshing the page (or coming
back tomorrow) doesn't lose it and doesn't require calling the LLM again. The Regression page has two
tabs:

- **הרצה נוכחית (Current run)** – pick a prompt, run the suite, see the live report.
- **היסטוריה והשוואת A/B (History & A/B Comparison)** – every past run, newest first; pick any two
  (e.g. the active prompt vs. a candidate) to compare them case-by-case. Each suite case is classified
  as *improved*, *regressed*, *unchanged*, or present in only one of the two runs (`only_a`/`only_b`
  – the suite itself can change between runs), with the score delta shown per case and for the
  headline metrics. This is pure read-side diffing over two already-scored runs
  (`api/routes/regression.py:_diff_cases`) – it never re-scores anything, so it cannot affect
  `services/regression/scorer.py`.

### Ground-truth labeling ("תיוג") – `/labeling`
Before this page existed, growing the suite meant a developer hand-writing an `expected.json`.
The **תיוג** page in the Backoffice lets anyone do the same thing through a form:

1. Upload the source PDF/image (or open an existing case to correct it).
2. Transcribe the document's fields exactly as printed – the same fields, in the same shape,
   the AI extraction pipeline itself produces.
3. Save. The case name becomes the suite file stem (`<name>.pdf` / `<name>_expected.json`);
   non-alphanumeric characters are stripped before it ever touches the filesystem
   (`services.regression.labeling.sanitise_case_name`), guarding against path traversal.

Saving a case runs the same deterministic business-rule checks used elsewhere
(`services/validation/business_rules.py`) against the transcription and returns any findings as
**non-blocking warnings** – a ground truth may faithfully preserve a supplier's own arithmetic
mistake, and catching the AI failing to preserve that same mistake is exactly what regression
testing is for, so a warning is surfaced, never a rejection.

This also doubles as the natural place to fix a `NEEDS_REVIEW` document from the Sandbox: correct
its fields once, save it as a labeled case, and that correction becomes a permanent regression
guard against the same mistake recurring.

### API
| Endpoint | Purpose |
|---|---|
| `POST /api/regression/run?prompt_id=<id>` | Replays the suite with that prompt version (default: the active one), scores it, **persists it as a Run History row**, and returns the report (now including `id`/`created_at`). 409 if no real AI provider is configured. |
| `GET /api/regression/runs?prompt_id=<id>` | Lists past runs (newest first, optionally filtered by prompt), for the History tab. |
| `GET /api/regression/runs/{id}` | One past run in full, including its per-case results. |
| `DELETE /api/regression/runs/{id}` | Removes a run from history. |
| `GET /api/regression/runs/compare?run_a=<id>&run_b=<id>` | Case-by-case diff of two past runs, plus headline metric deltas – powers the A/B Comparison view. |
| `GET /api/regression/cases` | Lists every labeled case. |
| `GET /api/regression/cases/{name}` | Returns one case's ground truth (for editing). |
| `GET /api/regression/cases/{name}/document` | Streams a case's source file (for the preview pane). |
| `POST /api/regression/cases` | Creates or updates a case (`multipart/form-data`: `case_name`, `expected_json`, optional `file`). |
| `DELETE /api/regression/cases/{name}` | Removes a case. |

### Running the suite from the CLI
```bash
cd backend && python -m services.regression.runner --suite-dir ../data/regression_suite
```
Requires a real `GEMINI_API_KEY` (or `OPENAI_API_KEY`) in `.env` – like production ingestion, this calls
the live model. The CLI uses a neutral built-in prompt; use the Backoffice / API to evaluate a stored
prompt version.

## Access & deployment
All ports in `docker-compose.yml` are bound to `127.0.0.1`, so the stack is reachable only from the
machine running it, with `CORS_ORIGINS` configuring allowed browser origins. Backoffice routes
**fail closed by default** and require either per-user **Supabase Auth** (verified JWT tokens via
`SUPABASE_JWT_SECRET`, JWKS, or Supabase `/auth/v1/user`) paired with an administrator approval
workflow (`PENDING`, `APPROVED`, `REJECTED`, `SUSPENDED`) and RBAC (`ADMIN` / `USER`), or optional
`BACKOFFICE_API_KEY` (`X-API-Key`) for headless scripts. If no authentication secret or provider is
configured, Backoffice endpoints return `503` (unless running offline `pytest` fixtures). Protected
document previews and Excel exports authenticate via `Authorization: Bearer` requests rather than
query-string JWTs, and interactive Sandbox/Regression AI calls support ephemeral **BYOK** headers
(`X-Gemini-API-Key` / `X-OpenAI-API-Key` stored strictly in browser `sessionStorage`). The
production webhook (`POST /api/email/inbound`) also fails closed unless `INBOUND_EMAIL_TOKEN` (or
`BACKOFFICE_API_KEY`) is configured.

The financial dashboard shows **operational** data by default – emailed documents read by a real AI
provider. Sandbox uploads and `mock` extractions are test activity and appear only when "include tests"
is selected. Totals are reported per currency and never added across currencies.
