# Design Doc: RFP Response Automation

**Status:** Draft v0.9 (implementation decisions folded in; see section 20)
**Owner:** Arpnik
**Last updated:** 2026-12-05

---

## 1. Summary

RFP Response Automation is an app that helps an air-freight client's RFP Response Team turn shipper Requests for Proposal into priced, routed quotes. The app reads RFPs and transit tables from CSV or Excel files, whatever their column names, and plans routes with deterministic code. AI agents handle the parts that need language understanding: labeling ambiguous emails, extracting requirements and prices from free text, reading shipper replies, and drafting messages. Humans approve each consequential decision and handle any email the agents cannot classify with confidence.

The client's inbox is general purpose. It receives RFPs, pricing replies, shipper replies, and anything else, such as marketing or price questions. Every email is triaged, and anything unclear goes to a human. Several RFPs, shippers, and pricing requests can be in progress at once. Each is linked by unique reference codes that appear in every outbound email and are requested in every reply. An Agent Orchestration panel shows what the agents are doing, and Langfuse records every LLM call and agent step for developers.

## 2. Goals and non-goals

**Goals**

- Import RFPs, transit tables, and pricing replies from CSV or Excel files, whether uploaded or received by email, even when column names differ from what we expect.
- Triage every email in the client's inbox into a label: RFP, pricing reply, shipper reply, other, or needs review.
- Find feasible routes for each lane with deterministic code, using the transit table. Flag lanes that cannot be served.
- Request prices from the pricing team by email (one email per RFP that lists every lane with its lane reference), and parse their replies, which may arrive in parts.
- Draft a quote email per shipper, with route, service availability, price per ton, and a proposal reference. Ask for an accept or reject, with an optional reason.
- Read shipper decisions from text, including whether a reason was given.
- Show, for each proposal, when it was sent and how long we have been waiting for the shipper's reply.
- Support several RFPs, shippers, and pricing requests at the same time, linked by unique reference codes.
- Discover shippers from inbound RFP emails, match each sender to a stored shipper record, and send unknown senders to a human for review before any quote is sent.
- Give a human a UI view of every email, with the agent's label, confidence, threshold, and reasoning, and a way to label any email by hand and process it.
- Record the source and reasoning of every agent step, so any decision can be traced back to the email and text that caused it.
- Let the user choose the route priority rule in the UI.
- On acceptance, schedule a kickoff meeting and store the proposal in a SQL database.
- Orchestrate all agent work as a LangGraph graph with explicit human checkpoints.
- Route every LLM call through LlamaIndex with structured (Pydantic) outputs, using Anthropic models.
- Trace every LLM call, agent step, and email action in Langfuse.
- Keep frontend, backend, and AI workflow code in separate folders, with all Pydantic models in one place, and manage Python with uv.

**Non-goals (for this version)**

- Paid or production email infrastructure. This version uses free Yahoo Mail accounts over standard SMTP and IMAP. The mail servers are picked from each account's address, so another mailbox provider can be swapped in by changing the addresses only (section 8.9).
- Live schedule or cost data. Routing uses only the transit table we're given.
- Multi-tenant auth or multiple RFP teams using the app at once. One team uses the UI.
- Automatic replies to anything labeled `other`. Those emails are only shown to a human.
- A shipper portal or sign-up flow. Shippers reach the app only by email.
- Automatic reminders to shippers who don't reply. The app shows how long we've been waiting; a human decides whether to chase.

## 3. Configuration

Settings fall into two groups. The split matters because some values are set by the developer and some by the user.

**Environment file (`.env`, never committed).** Set by the developer. Changing these needs a restart.

| Setting | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | Key for the Anthropic API |
| `LLM_MODEL` | Anthropic model name, for example the model ID you choose |
| `LLM_TEMPERATURE` | Sampling temperature. Default `0`. Sent only to models that accept it; current Claude models (for example `claude-sonnet-5-5`) reject non-default sampling parameters, so LlamaIndex drops it and the recorded parameters say so. |
| `LLM_EFFORT` | Effort level sent with each call (`low`, `medium`, `high`, `xhigh`, `max`). Default `medium`. |
| `LLM_MAX_TOKENS` | Output token limit per call |
| `LLM_MAX_RETRIES` | Validation retries per call. Default `1`. |
| `TRIAGE_MIN_CONFIDENCE` | Minimum LLM confidence to accept a triage label. Default `0.85`, tuned after testing. |
| `EMAIL_SMTP_HOST`, `EMAIL_SMTP_PORT`, `EMAIL_SMTP_SECURITY`, `EMAIL_IMAP_HOST`, `EMAIL_IMAP_PORT`, `EMAIL_SPAM_FOLDER` | Optional. Needed only for an address whose domain has no preset; they win over a preset when set (section 8.9) |
| `APP_EMAIL`, `APP_EMAIL_PASSWORD` | App inbox (address and app password) |
| `PRICING_EMAIL`, `PRICING_EMAIL_PASSWORD` | Pricing team address. The app needs only the address; the password is used by the simulator to reply as the pricing team. |
| `EMAIL_POLL_SECONDS`, `EMAIL_POLLER_ENABLED` | How often the backend reads the app inbox (default 30 s), and a switch to turn polling off |
| `DEV_EMAIL_INJECTION` | Development only. Lets the simulator inject inbound emails through `POST /dev/inject-email` without a mailbox. Turn off outside development. |
| `PRICING_FOLLOWUP_MAX_ATTEMPTS` | Follow-ups to the pricing team before the pricing review checkpoint opens. Default `2`. |
| `DATABASE_URL` | PostgreSQL connection string |
| `STORAGE_DIR` | Where original files, raw emails, attachments, and .ics files are stored. Default `storage/`. |
| `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Optional Langfuse Cloud connection. With empty keys, traces go to the local trace log (section 7.3). |
| `LANGFUSE_PROJECT_ID` | Optional. Lets the orchestration panel link each step to its Langfuse trace. |
| `TRACE_LOG_DIR`, `TRACE_LOG_MAX_MB`, `TRACE_LOG_BACKUPS` | Local trace log location (default `logs/`), rotation size (default 10 MB), and rotated files kept (default 5) |

The model name and its parameters are in `.env` so they can be changed without a code change. Each LLM call records the model and parameters it used, so a result can be reproduced later.

**Database settings (edited in the UI).** Set by the user, and stored with who changed them and when.

| Setting | Default | Options |
|---|---|---|
| Route priority | Fewest legs, then shortest total transit time | Fewest legs, then shortest total transit time; shortest total transit time, then fewest legs; lowest cost (disabled until cost data is imported) |
| Maximum legs per route | 2 | 1 to 4. Applies the next time routes are planned. |
| Transit tables | every upload valid | Each uploaded transit-table file can be invalidated or re-validated as a whole (§7.5). Stored as the `active` flag of that file's `flight` rows; each change is an `agent_step` with the reviewer's name. |

## 4. System architecture

### 4.0 Overview

```
          ┌─────────────────────── Browser: React UI ───────────────────────┐
          │ Inbox · Imports · RFPs (checkpoint forms) · Shippers · Settings │
          │ Agent orchestration panel (docked, live) · Orchestration page   │
          └──────────────┬──────────────────────────────────┬───────────────┘
                   REST /api/*                      WebSocket /api/steps/ws
                         │                                  │
┌────────────────────────▼──────────────────────────────────▼─────────────────┐
│ backend (FastAPI)                                                          │
│   routes → services (record decision, then resume run) → WebSocket hub     │
│   email poller thread → ai_workflows inbox processing                      │
└────────────────────────┬─────────────────────────────────┬─────────────────┘
                         │                                 │
┌────────────────────────▼─────────────────────────┐  ┌────▼────────────────────┐
│ ai_workflows                                     │  │ PostgreSQL              │
│   LangGraph graph, one thread per RFP reference  │◄►│  app tables, agent_step │
│   nodes (section 7.4) and deterministic tools    │  │  LangGraph checkpoints  │
│   llm/ (LlamaIndex + Anthropic)                  │──► Anthropic API
│   observability/ (agent_step + tracing)          │──► Langfuse Cloud, or logs/traces.log
│   integrations/email: SmtpSender, ImapReader,    │◄─► Mail provider (from the address; Yahoo):
│     provider presets in config.py                │      app inbox, pricing team
└──────────────────────────────────────────────────┘
models: every Pydantic and SQLModel class, imported by all Python packages
scripts/simulator: plays the pricing team (real mailbox or inject) and shippers and others (inject)
```

- Inbound mail is read over IMAP by the poller, stored once, triaged, and either starts an RFP thread or resumes the one it belongs to.
- Outbound mail always goes through the outbox, which adds the reference markers and stores the message.
- A human decision is recorded on its `checkpoint` row first, and only then does the backend resume the thread.
- Every node writes `agent_step` rows. These are pushed live to the UI, and traced in Langfuse or, without Langfuse keys, in the rolling local trace log.

### 4.1 Components

| Component | Technology | Responsibility |
|---|---|---|
| Frontend | React (TypeScript) | Inbox review, RFP and proposal views, checkpoint approvals, settings, Agent Orchestration panel |
| Backend API | FastAPI | REST endpoints, WebSocket for live updates, starts and resumes LangGraph runs, persistence |
| Workflow orchestrator | LangGraph | Defines the agent graph, node order, and human checkpoints; persists state between steps |
| LLM layer | LlamaIndex with Anthropic models | Every LLM call, each returning a Pydantic object with confidence, reasoning, and evidence |
| File import | Python, deterministic first | Reads CSV and Excel files, maps their columns to our fields, validates values |
| Inbox triage | Python, deterministic first, LLM second | Labels each inbound email as RFP, pricing reply, shipper reply, other, or needs review |
| Reference matching | Python, deterministic | Links each reply to its RFP, lane, or proposal using reference codes and expected sender addresses |
| Routing engine | Python, deterministic | Route search and requirement matching against the transit table. No LLM. |
| Shipper matching | Python, deterministic | Matches each RFP sender to a shipper record; flags unknown senders and collects spam and authentication signals |
| Email integration | Python, standard SMTP and IMAP; provider presets (Yahoo Mail by default) | Sends from the app account; reads the whole inbox. Servers are picked from each account's address. |
| Simulator | Python script in `scripts/simulator/` | Sends presaved emails from test accounts (or injects them through the dev endpoint): pricing replies, shipper replies, RFPs, marketing and price questions |
| Calendar integration | Logged event plus .ics export | Kickoff meeting creation |
| Observability | Langfuse Cloud (free tier, optional); rolling local JSON log otherwise | Traces for LLM calls, LangGraph nodes, and email actions |
| Database | PostgreSQL (SQLite for quick local tests) via SQLModel | Emails, imports, triage results, references, proposals, decisions, audit trail, LangGraph checkpoints |
| Runtime | Docker Compose | Runs PostgreSQL, the backend, and the frontend (built app served by nginx, which forwards `/api` and WebSockets to the backend). The backend image is built from the repo root so it can include `models/` and `ai_workflows/`. |
| Quality gates | pre-commit, GitHub Actions | ruff and mypy for Python; ESLint, Prettier, and tsc for the frontend; run on every commit and in CI |

### 4.2 Dependency direction

```
frontend  ──HTTP/WS──▶  backend  ──imports──▶  ai_workflows  ──imports──▶  models
                           │                                                 ▲
                           └──────────────imports────────────────────────────┘
```

- The frontend talks to the backend only over HTTP and WebSocket. It never imports Python code.
- The backend starts and resumes workflows by calling `ai_workflows`. It does not contain agent logic.
- `ai_workflows` contains all LangGraph graphs, LLM calls, file import, triage, matching, routing, email and calendar integrations, and persistence (database engine, sessions, and repositories, shared by the graph and the backend so `ai_workflows` never imports `backend`).
- `scripts/` holds developer tools that drive the running app from outside: the email simulator and the git hook helpers. It may import `ai_workflows` and `models`; nothing imports it.
- `models` is imported by everyone and imports nothing from the other folders.

### 4.3 Design decisions

**D1. Deterministic first, LLM only where language is needed.** A step uses the LLM only if it must understand free text or an unfamiliar layout. Everything else is code. Specifically:

| Work | Method |
|---|---|
| Route search, route choice, transit table loading | Deterministic (routing engine). No LLM. |
| Price, tons, and transit-day validation; airport code checks | Deterministic |
| Reference code matching and expected-sender checks | Deterministic |
| Shipper matching and spam and authentication signals | Deterministic |
| Column mapping of CSV and Excel headers | Deterministic alias matching first. LLM only for headers that aren't matched. |
| Requirement text per lane | LLM for every lane (batches of about 20), returning services from the fixed enum plus free-text notes. Deterministic keyword rules run as a cross-check; any disagreement goes to requirement confirmation. (Changed in v0.6: phrasing such as "between 2 and 8 degrees C" defeated keyword-first parsing on 7 of 100 sample lanes.) |
| Triage of inbound email | Deterministic rules first. LLM only when rules don't decide. |
| Requirement text, pricing replies, shipper decisions, clarification and quote drafting | LLM, with structured output |

**D2. LangGraph owns orchestration. LlamaIndex owns LLM calls.** The graph decides what runs next and when a human must act. Each node that needs a model calls LlamaIndex with a Pydantic output class, so no node parses free text.

**D3. Human checkpoints are LangGraph interrupts.** When the graph reaches a checkpoint, it stops and persists its state in PostgreSQL. A reviewer's decision, sent through the API, resumes the graph from the exact point where it stopped. A pricing reply that hasn't arrived yet is handled the same way.

**D4. Each RFP is its own graph thread.** The LangGraph thread ID is the RFP's reference code. Several RFPs, each with several lanes, run as separate threads at the same time without mixing their state.

**D5. Every agent step records its source and reasoning.** Each step writes an `agent_step` row that names the source it used (an email, a span of its text, a file and column, a table row, or a human decision), the reasoning for its result, the evidence, and the confidence and threshold where they apply. Deterministic steps record the rule they applied. The orchestration panel reads these rows, and Langfuse receives the same step as a trace span.

**D6. All models are Pydantic, in one place.** Domain objects, database tables, API requests and responses, LLM output schemas, LangGraph state, events, and settings are all Pydantic models in the `models/` folder. Database tables use SQLModel, which is built on Pydantic, so the same class is both the schema and the table.

**D7. Humans gate outbound email.** Nothing is sent to the pricing team or to a shipper without a recorded approval at the relevant checkpoint. A shipper must be approved before any quote can be sent to it. Clarification requests are outbound, so they follow the same rule.

**D8. Email is the only channel to other parties.** The app never calls the pricing team or the shipper directly. This keeps the simulator and the real flow identical.

**D9. Shippers are discovered, not configured.** Any sender can submit an RFP. The app matches the sender to a stored shipper record. A sender that matches nothing creates a pending shipper, and a human decides whether to approve, link, or block it.

**D10. A reference code is not enough on its own.** A reply is matched to a reference only if its sender is the address expected for that reference. A pricing reply must come from the pricing address. A shipper's decision must come from that shipper's approved address. A reference in a message from any other sender goes to a human.

### 4.4 Real-time updates

The backend exposes one WebSocket channel per RFP, a separate channel for the inbox, and an `all` channel that carries every event. The UI keeps one connection to `all`: each event refreshes the affected views, and the orchestration panel filters it to the RFP, lane, or inbox in view. If the connection drops, the frontend reconnects with backoff and reloads history from REST.

## 5. Project structure

```
rfp-response-automation/
├── pyproject.toml                  uv workspace root; members: backend, ai_workflows, models; ruff, mypy, pytest config
├── uv.lock                         one lockfile for all Python packages
├── .pre-commit-config.yaml         hooks run before every commit (section 16)
├── .github/workflows/ci.yml        CI on push and pull request to main
├── frontend/                       React + TypeScript (Vite, Tailwind, React Query)
│   ├── src/
│   │   ├── pages/                  inbox, imports, RFP list, RFP detail (with proposal), shippers, orchestration, settings
│   │   ├── components/             orchestration panel and timeline, checkpoint forms (one per type), layout, UI kit
│   │   ├── api/                    typed client, response types, WebSocket hook
│   │   └── lib/                    live updates, panel focus, reviewer identity, formatting
│   ├── Dockerfile, nginx.conf      production build served by nginx, /api proxied to the backend
│   └── eslint.config.js, .prettierrc.json
│
├── backend/                        FastAPI
│   ├── pyproject.toml
│   ├── Dockerfile                  built with the repo root as context, uses uv
│   ├── app/
│   │   ├── main.py                 app factory, startup (tables, WebSocket hub, event bus)
│   │   ├── poller.py               background email poller (IMAP)
│   │   ├── manage.py               developer commands (init-db, reset-db)
│   │   ├── routes/                 HTTP and WebSocket routers, one file per resource
│   │   ├── services/               use cases: decide_checkpoint, resume after imports, response builders, runtime
│   │   ├── persistence/            FastAPI session dependency (engine lives in ai_workflows/persistence)
│   │   └── realtime/               WebSocket hub
│   └── tests/                      API tests and simulator-driven tests
│
├── ai_workflows/                   LangGraph, LlamaIndex, imports, triage, integrations
│   ├── pyproject.toml
│   ├── graphs/                     rfp_graph.py (graph and edges), runner.py (start, resume, retry), decisions.py
│   ├── nodes/                      one module per node (see section 7.4)
│   ├── llm/                        LlamaIndex Anthropic client, prompt templates, structured calls
│   ├── persistence/                database engine and sessions, repositories
│   ├── tools/
│   │   ├── routing/                deterministic routing engine (engine.py), in-memory transit graph (graph.py),
│   │   │                           and the DB-backed transit-table service that keeps them in step (transit.py)
│   │   ├── shipper_matching/       deterministic sender matching and spam signals
│   │   ├── references/             reference code generation and matching rules
│   │   ├── triage/                 deterministic triage rules, then the LLM triage call
│   │   ├── requirements/           keyword rules used as the cross-check
│   │   └── imports/                CSV and Excel reading, alias matching, value validation
│   ├── integrations/
│   │   ├── email/                  provider presets (config.py), SMTP sender, IMAP reader, inbox processing, outbox
│   │   └── calendar/               kickoff meeting and .ics export
│   ├── observability/              tracing (Langfuse or local log), agent_step recorder, event bus
│   └── tests/
│
├── models/                         ALL Pydantic models, shared by every folder above
│   ├── pyproject.toml
│   ├── config/                     environment settings and user settings
│   ├── domain/                     Rfp, Lane, Route, PricingResponse, Proposal, References
│   ├── imports/                    canonical lane, transit, and pricing row models; column mapping
│   ├── db/                         SQLModel tables
│   ├── llm/                        base decision type and output schemas for LlamaIndex calls
│   ├── events/                     AgentStep and related types
│   ├── workflow/                   LangGraph state model
│   └── api/
│       ├── request/                one module per endpoint's request body
│       └── response/               one module per endpoint's response body
│
├── scripts/
│   ├── simulator/                  email simulator (section 8.8) and the email round-trip check
│   │   └── scenarios/
│   │       ├── pricing/            pricing-team replies, kept apart from the other senders
│   │       ├── shipper/            RFPs and replies from the test shipper
│   │       ├── other/              unknown senders, marketing, spoofed and mismatched senders
│   │       └── suites/             lists of scenarios sent back to back
│   └── hooks/                      helpers called by pre-commit
│
├── data/                           transit table and sample RFP (mock data)
├── docs/                           design doc and decision records
├── docker-compose.yml              PostgreSQL, backend, frontend (Langfuse is on Langfuse Cloud)
└── README.md
```

**Folder rules**

- Every Pydantic model lives under `models/`. No model classes are declared inside `backend/` or `ai_workflows/`.
- API request and response models live in `models/api/request/` and `models/api/response/`, one module per endpoint.
- LLM output classes live in `models/llm/`, and all of them extend one base class (section 7.2).
- Prompts live in `ai_workflows/llm/` as text templates, not in models.
- Python is managed with uv. One workspace at the root has one lockfile. Each package has its own `pyproject.toml`. Commands run through `uv run`, and the Dockerfile installs with `uv sync`.
- The frontend uses Node 22 (`frontend/.nvmrc`) and npm, with its own lockfile.

## 6. File import and column mapping

RFPs, transit tables, and pricing replies can arrive as CSV or Excel files, either uploaded in the UI or attached to an email. Column names vary, so each import goes through the same mapping process.

### 6.1 Canonical fields

| Dataset | Canonical fields |
|---|---|
| Shipper RFP lanes | origin airport, destination airport, tons, max transit days, requirements text |
| Transit table | origin airport, destination airport, transit days, available services |
| Pricing reply | lane reference, price per ton, currency |

### 6.2 Steps

1. **Read the file (deterministic).** CSV is read as text. Excel is read sheet by sheet, and the user chooses the sheet if there is more than one. The original file is stored unchanged, with its hash.
2. **Match headers (deterministic).** Each header is normalized (lowercased, punctuation and extra words removed) and checked against a list of known names for each canonical field. For example, `Origin (airport)`, `From`, and `Origin` all map to origin airport. Exact and alias matches are accepted directly.
3. **Map the rest with the LLM.** Headers still unmatched go to an LLM call that returns a `ColumnMapping`: the source header, the canonical field, confidence, reasoning, and the sample values it relied on. Its output is a proposal, not a decision.
4. **Check the mapping.** A mapping is used automatically only if each mapped field's confidence meets the threshold and no canonical field is mapped twice. Otherwise the import goes to a human, who confirms or corrects the mapping in the UI.
5. **Validate values (deterministic).** Tons and days must be numbers. Airport codes must be three letters. Services must come from the fixed list. Rows that fail are shown to the user with the reason, not dropped silently.
6. **Store the result.** The import is saved as an `import_job`, with the mapping used, how each column was mapped (alias, LLM, or human), and the threshold in force. Each normalized row keeps a pointer back to its import job and source row.

### 6.3 Where imports come from

- **Uploads:** RFP sheets and transit tables uploaded in the UI. Transit tables come only from uploads; nothing is seeded. Uploads are additive: each mapped transit table adds its flights to the database and to the in-memory routing graph next to the earlier valid files (§7.5). An RFP that reaches routing with no valid transit table waits at the `transit_table_required` checkpoint, and every waiting RFP continues as soon as one is uploaded or re-validated.
- **Email attachments:** an RFP sent by a shipper, or a pricing reply with a spreadsheet, is processed the same way. The attachment is stored against its email, and can be viewed and downloaded from the Inbox and from the Intake stage of the RFP's workflow progress (§13.1).
- **Our outbound quote:** the quote email is text. It may also include a CSV attachment in our canonical layout, which needs no mapping.

## 7. Agents, workflow, and LLM calls

### 7.1 LangGraph graph

The graph is defined in `ai_workflows/graphs/rfp_graph.py`. Its state is `RfpWorkflowState` in `models/workflow/`, a Pydantic model that holds the RFP reference, shipper ID (empty until reviewed), import job IDs, lane statuses, lane references, selected routes, pricing responses, the current checkpoint, and the Message-IDs of outgoing and incoming emails.

**Nodes and edges**

```
ingest (import file, map columns, validate; RFP reference and one lane reference per lane created)
  → [interrupt: column_mapping_review] if any mapping is low confidence
  → discover_shipper (match sender; [interrupt: shipper_review] if no approved match)
  → parse_requirements (LLM for every lane in batches, keyword rules as a cross-check)
  → [interrupt: requirement_confirmation] if any lane is ambiguous or the two disagree
  → plan_routes (deterministic, over the in-memory transit graph; [interrupt: transit_table_required] until a valid transit table exists)
  → [interrupt: lane_override] if any lane is infeasible
  → [interrupt: route_plan_approval]                    CHECKPOINT 1 (approve, edit routes, decline, re-plan, or close)
  → create_lane_references (registers each lane reference, expected sender = pricing address)
  → send_pricing_requests (ONE email per RFP: lane table in the body and as CSV; RFP reference in subject and footer)
  → await_pricing_replies (poller resumes graph by RFP or lane reference; replies may be partial)
        ├─ reviewer clicks "Send follow-up"   → send_pricing_followup (missing lanes only) → await_pricing_replies
        ├─ reviewer clicks "Enter prices"     → [interrupt: pricing_review]
        └─ reply arrives                      → parse_pricing_replies (table import, or LLM); latest price per lane wins
  → check_all_lanes_priced
        ├─ missing or unclear lanes → await_pricing_replies
        │     (after PRICING_FOLLOWUP_MAX_ATTEMPTS follow-ups → [interrupt: pricing_review])
        └─ complete                 → create_proposal_reference → draft_quote (LLM)
  → [interrupt: quote_approval]                         CHECKPOINT 2
  → send_quote (email, proposal reference in subject and footer; records sent time)
  → await_shipper_reply (poller resumes graph by proposal reference; UI shows days waiting)
  → classify_shipper_reply (LLM: intent, proposal reference, optional reason)
        ├─ no proposal reference, or intent unclear → [interrupt: clarification_approval] → send_clarification → await_shipper_reply
        ├─ question                                  → [interrupt: answer_shipper] → send_answer → await_shipper_reply
        ├─ reject (reason may be empty)              → record_rejection → END
        └─ accept (reason may be empty)              → kickoff_and_persist (one transaction)
                                                       → [interrupt: kickoff_approval] → send invite (.ics) → END
```

**Rules for nodes**

- A node reads from state, does one job, and returns an updated state. It writes an `agent_step` row before and after its work.
- A node that calls a model uses LlamaIndex. It never calls an LLM provider's SDK directly.
- A node that sends email goes through the email integration, never directly through SMTP.
- `send_quote` refuses to run unless the RFP's shipper record is `active`. An unapproved sender can never receive a quote, even if the graph is resumed by mistake.
- Interrupts persist state through the LangGraph checkpointer in PostgreSQL. A resumed run continues from the interrupted node.
- A resumed node runs again from its start, so every node is idempotent: it checks for a decided, unconsumed checkpoint (or already-stored rows) and skips work it has done.
- The backend records a decision on the `checkpoint` row first, then resumes the thread, and only if the thread is paused at that checkpoint. The poller resumes a thread only if it is waiting for that kind of email, never at a human checkpoint. Runs of one thread are serialized with a lock.

### 7.2 LLM calls with LlamaIndex

The app calls Anthropic models through LlamaIndex's Anthropic integration. The model name and parameters come from `.env` (section 3).

Every LLM call follows one pattern:

1. Load a prompt template from `ai_workflows/llm/prompts/` (each has a version line, recorded with the call).
2. Call the model through LlamaIndex's Anthropic `chat()`, with the JSON schema of a Pydantic output class from `models/llm/` as Anthropic's native structured-output format, and the effort level from `.env`.
3. Validate the reply against the class. If validation fails, retry up to `LLM_MAX_RETRIES` with the error message. If that fails too, or the model refuses or the API errors, the node sends the input to a human. (LlamaIndex's `structured_predict` is not used: it discards token usage and fixes the output limit, and forced tool choice is rejected by current Claude models.)
4. Compare the returned confidence with the threshold. Below the threshold, the result is not used automatically; it goes to the review queue.
5. Record the model, parameters, prompt version, and output in the audit trail and in the trace (Langfuse, or the local trace log).

**Base decision type.** Every LLM output class extends `LlmDecision`, which has three required fields:

- `confidence`: a number from 0 to 1.
- `reasoning`: a short explanation of why the result was chosen.
- `evidence`: a list of exact spans from the source text, each with the source ID (message or file), the quoted text, and its character or cell position.

Because every output carries its evidence, the audit trail can show which words led to each decision.

**Output classes**

| Output class | Used by | Fields (beyond `LlmDecision`) |
|---|---|---|
| `ColumnMapping` (in a `ColumnMappingBatch`) | column mapping for unmatched headers | source header, canonical field (or none), sample values used |
| `EmailTriage` | inbox triage, when deterministic rules don't decide | label (rfp_candidate, pricing_reply, shipper_reply, other) |
| `RequirementExtraction` (in a `RequirementExtractionBatch` of about 20 lanes) | parse_requirements | lane reference, required services (from a fixed enum), free-text notes (for example "on every leg"), ambiguous phrases |
| `PricingReplyExtraction` | parse_pricing_replies | list of (lane reference, price per ton, currency, unclear flag) |
| `QuoteDraft` | draft_quote | subject, body, per-lane summary |
| `ShipperReplyClassification` | classify_shipper_reply | intent (accept, reject, question, other); proposal reference (nullable); reason (nullable); question (nullable); proposed kickoff time (nullable) |
| `ContactExtraction` | discover_shipper | sender name and company from the From header or signature (nullable) |
| `EmailDraft` | request_clarification, answer_shipper | subject, body |

For a batch output, the step records the lowest confidence in the batch, and each lane's result is also recorded on its own step.

The fixed services enum is: `FRAGILE_HANDLING`, `DANGEROUS_GOODS`, `HIGH_VALUE_SECURITY`, `OVERSIZED_CARGO`, `TEMPERATURE_CONTROLLED_2_8C`, `STANDARD_GENERAL_CARGO`.

### 7.3 Observability: Langfuse, or a local trace log

- Every RFP run is one Langfuse trace, with `session_id` set to the RFP reference so all runs for one RFP group together.
- Each LangGraph node is a span. Each LlamaIndex call is a generation, with model, prompt version, output, confidence, token counts, and latency.
- Each email send, each poll, each file import, and each triage decision is a span, with the Message-ID, file name, and reference codes as metadata.
- The routing engine's output for each lane is attached to the lane's span, so a developer can see why a route was chosen.
- Langfuse runs on Langfuse Cloud (free tier). The host and keys are set in `.env`; the host is read from `LANGFUSE_HOST` or `LANGFUSE_BASE_URL` and must match the keys' region.
- The client is Langfuse SDK 5 (OpenTelemetry-based). Each run is a root span from `start_as_current_observation`, with the session ID and trace name propagated to every child; spans and generations are child observations. Keys are checked once at startup (`auth_check`); a failure is reported in `/config` as `tracing_error` and the run falls back to the local log.
- **Langfuse is optional.** With no keys, the app runs normally and writes the same traces, spans, and generations to a rolling local log, `TRACE_LOG_DIR/traces.log`.
  - Format: one JSON line per event, with `ts`, `kind` (trace, span, generation, trace_end), `trace_id`, `session_id` (the RFP reference), `name`, input, output, metadata, and for generations the model, parameters, and token usage.
  - Size: long fields are cut at 20,000 characters. The file rotates at `TRACE_LOG_MAX_MB` and keeps `TRACE_LOG_BACKUPS` old files.
  - Each `agent_step` still records its trace ID, so a step in the panel can be found in the file.
- **Failures fall back too.** If the keys are set but Langfuse fails to start or to create a trace, that run is written to the local log. If the log folder can't be written, events go to the backend's own log.
- **Tracing never raises.** No tracing failure reaches a node.
- **Status:** `/config` reports `tracing` (`langfuse` or `local`) and the log path (the UI status bar no longer shows it, since v0.8).

Langfuse is for developers and cost tracking. The Agent Orchestration panel is for reviewers, and reads from `agent_step`.

### 7.4 Nodes

| Node module | Type | Input | Output |
|---|---|---|---|
| `ingest.py` | Deterministic, with file import and column mapping | Uploaded file or inbound email attachment | RFP reference, lanes, sender address, raw text, import job |
| `triage_email.py` | Deterministic rules, then LLM (`EmailTriage`) | Any inbound email | Label, confidence, threshold, reasoning, evidence |
| `discover_shipper.py` | Deterministic (shipper matching), plus `ContactExtraction` | Sender address, sender domain, From header | Matched shipper, or a pending shipper and a review interrupt |
| `parse_requirements.py` | LLM per batch of lanes, keyword rules as cross-check | Raw requirement text per lane | Services and notes per lane; disagreements to requirement confirmation |
| `plan_routes.py` | Deterministic (routing engine) | Lane, the in-memory transit graph, required services, route priority and max-legs settings | Candidate routes and selected route per lane |
| `create_lane_references.py` | Deterministic | Approved routes | Registers each lane reference (created at ingest) with the pricing address as expected sender |
| `send_pricing_requests.py` | Email | Approved routes and lane references | One pricing request email per RFP (lane table and CSV), Message-ID stored on each lane's request row |
| `await_pricing_replies.py` | Poller | Pending lane references and Message-IDs | Matched replies, which resume the graph |
| `parse_pricing_replies.py` | Deterministic if the reply is a table, otherwise LLM | Reply text or attachment | Prices per lane; the latest price per lane is current |
| `send_pricing_followup.py` | Email (reviewer-triggered) | Missing lanes | Follow-up listing only the missing lanes |
| `pricing_review.py` | Human checkpoint | Missing or unclear lanes | Prices entered by a person, or lanes declined |
| `create_proposal_reference.py` | Deterministic | Priced lanes | Proposal reference |
| `draft_quote.py` | LLM | Priced lanes, routes, and proposal reference | `QuoteDraft` |
| `send_quote.py` | Email | Approved quote | Sent Message-ID and sent time |
| `classify_shipper_reply.py` | LLM | Shipper reply | `ShipperReplyClassification` |
| `request_clarification.py` | Email (after approval) | Missing reference or unclear intent | Clarification email and sent time |
| `answer_shipper.py` | LLM draft, email after approval | Shipper's question | Answer email and sent time |
| `record_rejection.py` | Deterministic | Rejection | Proposal rejected, reason or null |
| `kickoff_and_persist.py` | Deterministic | Accepted proposal | Kickoff meeting record (2 days after acceptance at 10:00 UTC, or the time the shipper proposed), proposal rows in one transaction |
| `kickoff_approval` (same module) | Human checkpoint, then email | Kickoff meeting | Invite with .ics sent after approval; the UI can reschedule later and sends an updated invite |

### 7.5 Routing engine

The routing engine lives in `ai_workflows/tools/routing/`. It has no LLM dependency and no I/O of its own. Its inputs are the transit graph, a lane, and the route priority and max-legs settings. Its outputs are every candidate route, the selected route, and, for an infeasible lane, the reason and the nearest partial routes.

**Transit graph (in memory).** The graph is an adjacency map (`origin airport → flights leaving it`) held once per backend process, so routing never reads the `flight` table.

- **Source of truth:** the database. A `flight` row belongs to one transit-table upload (`import_job_id`); `active` says whether that upload is valid.
- **Startup:** the app builds the graph from every active flight before it serves requests (`load_graph_from_db`). If anything reads the graph before that (tests, scripts), it is loaded on first use.
- **Upload (additive):** a mapped transit table's rows are written to `flight`, then added to the graph. Earlier valid uploads stay. Loading the same import twice adds nothing.
- **Newest file wins:** when several valid uploads have flights for the same origin→destination pair, only the flights from the newest upload (highest import job ID) are used for that pair. Duplicates inside one file are all kept. Settings shows, per file, how many flights are in use and how many are hidden by a newer file.
- **Invalidate / re-validate:** a whole uploaded file at a time, from Settings. The database is updated first, then the graph. Rows are never deleted. Re-validating resumes RFPs waiting at `transit_table_required`.
- **Consistency:** writers (upload, invalidate, re-validate) hold one lock across the database write and the graph update, and publish a new immutable snapshot. A lane being routed reads one snapshot, so it never sees a half-applied change.
- **Effect on RFPs:** routes already chosen are stored on `route` rows and are not changed. New routing, and re-plans at Checkpoint 1, use the current graph.
- **Scope:** the graph is per process. The API process runs every workflow, so this is one graph. Running several API processes would need a reload signal (future work).

**Route search.** For each lane, a depth-first search from the origin enumerates every simple route (no airport visited twice) to the destination with at most the configured number of legs (the "maximum legs" setting, default 2). Every route is evaluated and kept as a candidate, so the reviewer can pick another at Checkpoint 1. A route is feasible only if every requested service is available on every leg (standard general cargo is the baseline that every flight carries) and its total transit time is within the lane's maximum.

**Infeasible lanes.** If no route is feasible, the reason says which of these applies: no route within the leg limit, every route too slow (with the fastest time), or services missing (with the list). The three nearest partial routes (fewest unmet services, then smallest overrun, then the priority order) go to the lane override checkpoint.

**Route priority.** The selected route is chosen by the user's setting:

- Fewest legs, then shortest total transit time (default).
- Shortest total transit time, then fewest legs.
- Lowest cost. Disabled until cost data is imported.

**Transit time.** Each leg's transit days from the table are summed to give a route's total. Connection time is not modeled (assumption A3).

Ties under the priority rule are broken by the route's path text, so the same input always selects the same route. Each selected route records the rule and the setting that produced it, and the step records which transit-table uploads the graph was built from, so it can be traced like any other step.

## 8. Email integration

### 8.1 Accounts

| Account | Role | Who operates it | Credentials |
|---|---|---|---|
| App | The client's inbox. The app sends from here and reads everything that arrives. | The app | `APP_EMAIL`, `APP_EMAIL_PASSWORD` |
| Pricing | The pricing team. One address (A12). | Simulator script in testing | `PRICING_EMAIL`, `PRICING_EMAIL_PASSWORD` |
| Shippers | Any sender. Discovered from the mail that arrives in the app inbox (section 8.10); never configured. | Real shippers; in testing, the simulator (inject) or any mailbox the tester owns | none |
| Other senders | Marketing, price questions, unknown senders | Real senders; in testing, the simulator (inject) | none |

The app and pricing accounts are Yahoo Mail accounts (the default provider, section 8.9). Each uses an app password, generated on the Yahoo account security page. Credentials live in the `.env` file. The app's production code reads only the app account's credentials and the pricing address. (v0.6: the test shipper and other-sender accounts were removed, because shipper details come from the inbox, not from configuration.)

### 8.2 Message flow

```
App ──SMTP──▶ Pricing            pricing request, one per RFP, listing each lane with its lane reference
App ◀──IMAP── Pricing            price replies (possibly several, each covering some lanes), carrying the RFP or lane references
App ──SMTP──▶ Approved shipper   quote, with proposal reference and an accept or reject request
App ◀──IMAP── Any sender         RFPs, shipper replies, pricing replies, and other mail
```

### 8.3 Adapter

`ai_workflows/integrations/email/` contains:

- `config.py`: the only provider-specific code. It holds the provider presets, the domain-to-preset table, and the provider-neutral constants (reference header, retries, fetch window). `mail_server(address)` returns the servers for one account (section 8.9).
- `client.py`: `SmtpSender.send(OutboundEmail) -> (message_id, message)`, over SMTP with implicit TLS or STARTTLS as the provider requires (Yahoo: `smtp.mail.yahoo.com`, port 465, SSL). It retries with backoff.
- `reader.py`: `ImapReader.fetch_new() -> list[InboundEmail]`, over IMAP with TLS (Yahoo: `imap.mail.yahoo.com`, port 993), reading the whole INBOX from any sender, and optionally the spam folder. It stores the full text, raw headers, and attachments. It sends the IMAP `ID` command where the server supports it, which Yahoo expects.
- `inbox.py`: stores each inbound email once, triages it, links it, and starts an RFP run or resumes the run a reply belongs to. The same path handles a human's manual triage.
- `outbox.py`: every app email goes through here; it adds the reference to the subject, header, and footer and stores the outbound row.
- The poller (`backend/app/poller.py`) runs every `EMAIL_POLL_SECONDS` in a backend thread and passes new mail to `inbox.py`. Messages are read with `BODY.PEEK`, so they stay unread in the mailbox.
- Outbound email always needs the app mailbox. Without its credentials, a run pauses with an error at its first send, and the UI warns before a reviewer approves a checkpoint that sends email. There is no development outbox (decided in v0.6).

`SmtpSender` and `ImapReader` work with any account whose servers `mail_server` can resolve. The simulator and the round-trip check use the same classes with the pricing account's credentials, so the send and read paths are tested identically. Both classes sit behind the `EmailSender` and `EmailReader` protocols, so a provider with an HTTP API (section 8.9) can be added as a new class without touching the nodes.

### 8.4 Inbox triage

Every inbound email goes through triage, in this order:

1. **Reference match (deterministic).** Look for reference codes in the subject, the `X-RFP-Ref` header, and the body footer. A match counts only if the sender is the address expected for that reference (D10). A pricing reply with a lane reference from the pricing address is labeled `pricing_reply`. A decision with a proposal reference from that shipper's approved address is labeled `shipper_reply`. A reference from any other sender is labeled `needs_review`, with reason `reference_sender_mismatch`.
2. **Threading match (deterministic).** If there is no reference, match `In-Reply-To` or `References` to a message we sent. A match from the expected sender is labeled as above. Otherwise continue.
3. **Sender and shape rules (deterministic).** A message with a lane table attachment from any sender, or an RFP-like subject or body, is an `rfp_candidate`. Mail from a blocked sender is `other`, and is logged only.
4. **LLM triage (`EmailTriage`).** Everything left is classified by the LLM with confidence and reasoning. If confidence is at or above `TRIAGE_MIN_CONFIDENCE`, the label is used. Otherwise the email goes to `needs_review` with reason `low_confidence`.

Triage never sends a reply. An email labeled `other` is shown in the inbox, and a human decides what to do with it.

### 8.5 Matching replies to lanes and proposals

1. Each outgoing email carries three markers: a reference in the subject (such as `[RFP-7Q2K-L03]`), an `X-RFP-Ref` header, and a footer that repeats the reference and tells the reader how to respond: reply to the same email, or, in a new email, keep the reference in the subject line.
2. The app stores each outgoing Message-ID against its reference.
3. A reply is matched first by reference, then by `In-Reply-To`, then by subject. Each match must also pass the expected-sender check (D10).
4. An email that carries references for two different RFPs or proposals is `needs_review`.
5. Each inbound Message-ID is stored once, so a poll that runs twice creates no duplicate.
6. Pricing replies that match nothing are never accepted automatically. They go to `needs_review`, because the pricing team has one address (A12) and a mismatch means something is wrong.

### 8.6 Shipper decisions

The quote email asks the shipper to:

- Reply to the proposal email, keeping the proposal reference in the subject.
- State **accept** or **reject**.
- Optionally give a **reason** for the decision.

`classify_shipper_reply` extracts the proposal reference, the intent, and the reason from the text of the reply. The reason may be absent, so it is nullable. The evidence for each field is kept. Then:

- **Reference missing, or intent unclear:** the agent drafts a clarification request, asking for the reference and the decision only. A human approves it before it is sent (D7).
- **Reference present but not matched to a known proposal:** the email goes to `needs_review`.
- **Accept with reference:** the proposal moves to accepted, and kickoff runs. The reason is stored if one was given.
- **Reject with reference:** the proposal moves to rejected. The reason is stored if one was given, and is null otherwise. A missing reason does not trigger a clarification.

### 8.7 Waiting time

For each proposal the UI shows:

- The date and time the quote was sent.
- The date and time of the last message we sent to the shipper, which is the quote or any clarification sent since.
- The date and time of the shipper's last reply, or "no reply yet".
- The number of calendar days since our last message, while no reply has come in.

The app shows this only. It does not send reminders (non-goal).

### 8.8 Simulator

`scripts/simulator/` is a standalone script that sends presaved emails from its test accounts. Each scenario is a text file under `scenarios/`, split by sender: `pricing/` holds the pricing team's replies, separate from `shipper/` and `other/`. A file has header lines (sender, subject, what it needs, attachment generator, authentication results), a `---` line, and the body. Reference codes and prices are filled in from the running app's data, read through its API. `suites/` lists scenarios sent back to back.

Two transports:

- **Email** (`--via email`; pricing scenarios only, when `PRICING_EMAIL_PASSWORD` is set): sent by SMTP from the pricing mailbox and picked up by the app's poller.
- **Inject** (all shipper and other scenarios, and pricing scenarios without a password): posted to `POST /dev/inject-email` and processed exactly like a polled email. A shipper reply is injected from the address its RFP came from. This is the fallback for when the mail provider is unavailable (section 18), and the only way to test SPF or DMARC failures. It covers inbound mail only.

```
uv run python -m scripts.simulator list
uv run python -m scripts.simulator run pricing/with_reference [--rfp RFP-XXXX] [--via auto|email|inject] [--dry-run]
uv run python -m scripts.simulator run suites/several_rfps
```

| Scenario | Sender | What it tests |
|---|---|---|
| Pricing reply with lane reference | Pricing | Normal match |
| Pricing reply as a spreadsheet with different column names | Pricing | Column mapping |
| Pricing reply with no reference | Pricing | `needs_review` |
| Pricing reply missing a lane | Pricing | Follow-up loop |
| Pricing reply with an unusual unit | Pricing | Unclear price flagged |
| Shipper accept with proposal reference | Shipper | Kickoff path |
| Shipper reject with reason | Shipper | Rejection path with reason stored |
| Shipper reject with no reason | Shipper | Rejection stored with null reason, no clarification |
| Shipper reply with no reference | Shipper | Clarification request, approval needed |
| Shipper question | Shipper | Answer path |
| New RFP from the test shipper | Shipper | The normal path |
| New RFP from an unknown sender | Other | Shipper discovery and review |
| New RFP as a spreadsheet with unusual headers | Shipper | Column mapping and mapping review |
| RFP that fails SPF | Other | Warning on review form |
| Marketing email | Other | `other`, shown to a human |
| Price question about the app's quote, from a marketing address that quotes a proposal reference | Other | Sender mismatch (D10), `needs_review` |
| Several RFPs at once | Shipper and Other | Threads stay separate |

The price-question scenario matters most. A marketing sender that quotes a proposal reference must not be linked to that proposal, because the reference alone doesn't prove the sender is the shipper. The email goes to a human.

### 8.9 Mail provider

The app uses standard SMTP and IMAP and has no provider setting. Each account's servers are picked from its email address, so the provider follows from the addresses in `.env`.

- **This build:** Yahoo Mail (decided in v0.7).
  - SMTP `smtp.mail.yahoo.com:465` (SSL); IMAP `imap.mail.yahoo.com:993` (SSL).
  - Login with an app password from the Yahoo account security page.
  - The spam folder is called `Bulk` over IMAP.
- **Presets** in `ai_workflows/integrations/email/config.py`: Yahoo, Gmail, AOL, iCloud, Zoho, and Fastmail.
  - The address's domain picks the preset, first by exact domain (`icloud.com`, `me.com`, `zoho.com`, `fastmail.com`), then by the domain's first label (`yahoo`, `ymail`, `rocketmail`, `gmail`, `googlemail`, `aol`).
  - Matching by the first label also covers regional domains such as `yahoo.co.uk`.
  - The app and pricing accounts are resolved separately, so they may use different providers.
- **Overrides:** `EMAIL_SMTP_HOST`, `EMAIL_SMTP_PORT`, `EMAIL_SMTP_SECURITY` (`ssl` or `starttls`), `EMAIL_IMAP_HOST`, `EMAIL_IMAP_PORT`, and `EMAIL_SPAM_FOLDER` replace any preset value for both accounts. For an address whose domain has no preset, such as a company domain, `EMAIL_SMTP_HOST` and `EMAIL_IMAP_HOST` are required.
- **Spam folder:** found from the server's `\Junk` folder flag (RFC 6154), then by common names (`Bulk`, `Spam`, `Junk`), unless set explicitly. Mail found there is marked `spam` on the review form.
- **Switching provider** means changing the four account values in `.env`, restarting the backend, and running the round-trip check. Nothing else changes.
- **Validation:** an address without a preset or overrides, or an invalid override, is reported at startup as "email poller disabled" with the reason. It never fails silently.
- **Not covered:** providers that allow only OAuth logins (Outlook.com, Microsoft 365) and webhook-based services (Mailgun, SendGrid, Postmark, Amazon SES). Each would be a new `EmailSender` and `EmailReader` implementation, or a webhook route that feeds `inbox.py`. Both protocols already exist.

**Constraints of free accounts**

- Free providers don't publish firm sending limits and may change limits or sign-in rules without notice. The demo sends a few hundred messages at most.
- New accounts sometimes send to spam. The round-trip check reads the spam folder too and warns when a message lands there.

### 8.10 Shipper discovery

Shippers are discovered from the inbox, not configured in advance.

1. Triage labels the RFP candidate (section 8.4).
2. For each RFP candidate, the sender is matched:
   - **Exact address match** against `shipper_address` links the RFP to that shipper. No review is needed.
   - **Known domain, new address** produces a suggestion. A human confirms it with one click. The new address is not added automatically.
   - **No match** creates a `shipper` record with status `pending_review`, and sets the RFP to `pending_review`.
3. The `shipper_review` interrupt shows the reviewer a prefilled form with the sender's name (from the From header or signature, extracted by the LLM and editable), address, domain, the parsed lanes, and the spam and authentication signals from section 8.11. The reviewer can approve it as a new shipper, link it to an existing shipper, or block the sender.
4. Nothing is sent to a shipper that is not `active`. A blocked sender is remembered, so later mail from that address is labeled `other` and logged.

### 8.11 Sender verification and spam signals

- SPF, DKIM, and DMARC results come from the `Authentication-Results` header that the receiving provider adds (Yahoo and Gmail both do). A failed or missing result is shown as a warning on the review form. It does not reject mail automatically.
- The provider's spam verdict (the message was in the spam folder, or an `X-Spam-Flag` header) is shown the same way.
- The LLM never decides whether a sender is legitimate. Matching and signals are deterministic, and the human makes the decision.
- Replies go only to approved shipper addresses. Nothing is sent to the sender of a blocked message.

### 8.12 Inbox review and manual triage

Any email that triage can't label with confidence, and any email a human wants to look at, appears in the **Inbox** page of the UI.

- **Tabs:** All, Needs review, RFP, Pricing, Shipper, Other, each with a count.
- **Each email shows:** the full text, headers, attachments, sender, authentication signals, the agent's label, confidence, the threshold used, reasoning, and the evidence spans highlighted in the text.
- **Attachments:** every file can be downloaded. CSV and Excel files have **View**, which shows a preview table (first 50 rows, one tab per sheet) in the page. PDFs, images, and plain text open in a new browser tab. Any other type (HTML, SVG, Office documents) can only be downloaded, because its content type comes from the sender, and every attachment is served with `X-Content-Type-Options: nosniff`.
- **Actions:** mark the email as an RFP, a pricing reply, a shipper reply, or other. The human's choice is recorded with the reviewer's name. Processing then runs the matching node, with `actor = human` in its audit row.
- **Reference help:** if a human marks an email as a pricing or shipper reply, the UI asks which lane or proposal it belongs to, from a list of open references, and records that link.

The threshold is set in `.env` and shown read-only in the UI.

## 9. Data model

Tables are SQLModel classes in `models/db/`. Domain objects are plain Pydantic models in `models/domain/`.

| Entity | Key fields | Notes |
|---|---|---|
| `user_setting` | key, value, changed_by, changed_at | UI-editable settings: route priority and maximum legs. Each change is kept. |
| `import_job` | id, source (upload, email_attachment, transit_table), source_ref, file_name, file_hash, sheet_name, mapping, mapping_methods, mapping_confidence, threshold_used, status, created_at | One per file import. Keeps how each column was mapped. |
| `email_message` | id, message_id (unique), in_reply_to, references, from_address, to_address, subject, body_text, raw_headers, raw_source_path, received_at, sent_at, direction, spf, dkim, dmarc, spam_verdict | Every inbound and outbound email. Keeps the full content so any decision can be re-checked. |
| `email_attachment` | id, email_message_id, file_name, file_hash, stored_path, import_job_id (nullable) | Attachments, linked to any import they produced |
| `email_triage` | id, email_message_id, label, method (deterministic, llm, human), confidence, threshold_used, reasoning, evidence, decided_by, is_current, created_at | One row per triage decision. `threshold_used` is the value from `.env` at the time. |
| `review_item` | id, email_message_id (nullable), import_job_id (nullable), reason, status, resolved_label, resolved_by, resolved_at | Reasons: low_confidence, no_reference, reference_sender_mismatch, multiple_references, unknown_sender, clarification_needed, mapping_unclear |
| `reference` | ref (unique), kind (rfp, lane, proposal), rfp_id, lane_id, proposal_id, expected_sender, created_at | Every reference code and the sender address it must come from |
| `shipper` | id, name, status, approved_by, approved_at, created_at | Status: pending_review, active, blocked |
| `shipper_address` | id, shipper_id, email (unique), match_source | match_source: approved, linked, suggested. Only approved addresses receive email. |
| `rfp` | id, rfp_ref (unique), shipper_id (nullable until reviewed), sender_address, subject, import_job_id, received_at, status | Status includes pending_review |
| `lane` | id, rfp_id, seq, lane_ref (unique, set at ingest), import_job_id, source_row, origin, destination, tons, max_transit_days, raw_requirements_text, parsed_requirements, requirements_notes, requirements_method, requirements_confidence, keyword_services, ambiguous_phrases, status, decline_reason | Status: parsed, infeasible, routed, declined, priced, quoted, accepted, rejected |
| `flight` | id, import_job_id, source_row, origin, destination, transit_days, services (set), active | One row per flight in an uploaded transit table. `active` = the upload is valid; invalidating a file clears it on all of its rows. Routing reads the in-memory graph built from the active rows (§7.5). |
| `route` | id, lane_id, total_transit_days, legs (ordered), services_met, services_unmet, selected, rule_applied, priority_setting | Candidate routes; one is selected per lane |
| `pricing_request` | id, lane_id, sent_at, message_id, body, status, attempts | One row per lane; the lanes of one RFP share the Message-ID of the single request email |
| `pricing_response` | id, pricing_request_id, email_message_id, price_per_ton, currency, unclear, unclear_reason, raw_text, method, confidence, is_current | One row per price received; only the latest per lane is current |
| `proposal` | id, rfp_id, proposal_ref (unique), status, sent_at, last_sent_at, last_reply_at, message_id, decided_at, decision, reason (nullable), decision_email_id | Status: draft, pending_approval, sent, accepted, rejected. `last_sent_at` drives the waiting time in the UI. |
| `proposal_lane` | proposal_id, lane_id, route_id, price_per_ton, total_price | Snapshot of what was quoted |
| `kickoff_meeting` | id, proposal_id, scheduled_for, attendees, ics_ref | Created on acceptance |
| `checkpoint` | id, rfp_id, type, status, payload, decision, consumed, decided_by, decided_at, notes | Human approvals: what the reviewer saw, what they decided, and whether the graph has applied it |
| `agent_step` | id, thread_ref, email_message_id (nullable), import_job_id (nullable), node, actor (agent, human, system), action, source_ref, input_snapshot, reasoning, evidence, confidence, threshold, model, model_params, output, langfuse_trace_id, created_at | The audit trail and the orchestration panel. Every row has a source and a reasoning. |
| LangGraph checkpoint tables | managed by LangGraph's PostgreSQL checkpointer | Persist paused runs |

Settings from `.env` are not stored in the database. The model name and parameters used for each call are recorded on that call's `agent_step` row instead.

## 10. Actors and their steps

### 10.1 Shipper (external; any sender)

1. Sends an RFP: a lane table (origin, destination, tons, max transit days, and requirements) as a spreadsheet or in the email. Column names can differ from ours.
2. Receives the quote by email, with route, service availability, price per ton, and a proposal reference for each lane.
3. Replies to the proposal email, keeping the proposal reference in the subject, with accept or reject. May add a reason.
4. May also send unrelated mail to the same inbox, which the app labels `other`.

### 10.2 RFP Response Team (human, client)

1. Reviews each new sender in the prefilled form, and approves, links, or blocks it before any quote is sent.
2. Confirms column mappings for imports the app couldn't map with confidence.
3. Reviews anything in the Inbox that triage couldn't label, and marks it.
4. Reviews the parsed requirements for each lane, and corrects any the agent misread.
5. **Checkpoint 1 (route plan):** reviews the selected route for each lane and any infeasible lanes. Approves, edits a route, or declines a lane.
6. **Checkpoint 2 (quote):** reviews the drafted quote and prices, edits if needed, and approves for sending.
7. Approves or edits clarification requests before they go to a shipper.
8. Sets the route priority and maximum legs in the settings page, and invalidates or re-validates uploaded transit tables there.
9. Answers any shipper questions the agent passes on.
10. Watches the waiting time on each proposal and decides whether to chase.
11. Monitors kickoff status.

### 10.3 Pricing Team (external, one address)

1. Receives one pricing request email per RFP, listing every lane with its lane reference (also attached as CSV).
2. Replies with a price per ton per lane, keeping the references. It may reply in several emails, each covering some lanes; the latest price for a lane wins. The reply may be text or a spreadsheet. The simulator includes replies with missing references, missing lanes, odd column names, or unusual wording.

### 10.4 Agents (system)

**Column mapper (deterministic, then LLM).** Maps the headers of any imported file to our fields, using the order in section 6.2.

**Inbox triage (deterministic, then LLM).** Labels every inbound email, using the order in section 8.4. Each label comes with its method, confidence, threshold, reasoning, and evidence.

**Reference matcher (deterministic).** Links a reply to its RFP, lane, or proposal using reference codes and the expected-sender rule (D10). Mismatches go to review.

**Requirement parser (LLM, keyword cross-check).** The LLM reads every lane's requirement text in batches and returns services from the fixed enum plus free-text notes. Keyword rules check each result; a disagreement, an ambiguous phrase, or a failed LLM call sends the lane to the requirement confirmation checkpoint. Nothing is guessed.

**Shipper matcher (deterministic).** Matches the RFP's sender to a shipper record, using the rules in section 8.10. An unknown sender creates a pending shipper and pauses the run for review. No LLM is involved.

**Route planner (deterministic).** Finds all candidate routes within the limits, marks each with its unmet services, and selects one by the route priority setting. A lane with no feasible route is marked infeasible and goes to the override checkpoint.

**Pricing coordinator (email).** Registers each lane's reference after Checkpoint 1 approval, then sends one pricing request for the RFP. When lanes are still missing, the reviewer can send a follow-up listing only those lanes, or enter prices; after the maximum number of follow-ups, the pricing review checkpoint opens.

**Pricing reply parser (deterministic for tables, LLM for text).** Returns a `PricingReplyExtraction` for each reply. Prices are matched to lanes by reference, which the reference matcher has already checked. Missing or unclear prices go to a human.

**Quote drafter (LLM).** Returns a `QuoteDraft` covering each lane's route, service availability, and price, with the proposal reference, a request to reply with accept or reject, and an optional request for a reason. The draft is shown at Checkpoint 2, and is not sent until approved.

**Shipper reply classifier (LLM).** Returns a `ShipperReplyClassification`: intent, proposal reference (if any), and reason (if any). It drives the rules in section 8.6.

**Clarification drafter (LLM).** Drafts a request for a missing reference or an unclear decision. A human approves it before it is sent.

**Kickoff and persistence (deterministic).** Creates the kickoff meeting (logged step plus .ics file) and writes the proposal and its lanes to the database in one transaction.

### 10.5 Backend (the app's API)

- Starts a LangGraph run for each RFP, using the RFP reference as the thread ID.
- Enforces checkpoints by resuming the graph only after a recorded decision.
- Records every decision in the `checkpoint` table, and every human triage in `email_triage`.
- Stores route priority changes in `user_setting`.
- Serves the React UI over REST and WebSocket.

## 11. End-to-end flow

```mermaid
flowchart TD
    A["Email arrives in inbox"] --> T["Triage: reference, threading, rules, then LLM"]
    T -- "Low confidence or mismatch" --> NR["Human: Inbox review"]
    NR -- "Human labels it" --> R
    T -- "Other" --> OT["Shown in Other tab; no reply"]
    T -- "RFP" --> R["Import file; map columns; create RFP reference"]
    T -- "Pricing reply" --> PR["Match lane reference; resume lane"]
    T -- "Shipper reply" --> SR2["Match proposal reference; resume proposal"]

    R --> CM{"Column mapping confident?"}
    CM -- "No" --> MR["Human: confirm column mapping"]
    MR --> SM
    CM -- "Yes" --> SM{"Approved shipper match?"}
    SM -- "No" --> SRV["Human: review new shipper form"]
    SRV -- "Block" --> BL["Sender blocked; no reply"]
    SRV -- "Approve or link" --> C
    SM -- "Yes" --> C["Requirements: keyword rules, then LLM"]
    C --> D{"Ambiguous wording?"}
    D -- "Yes" --> H1["Human: confirm requirements"]
    H1 --> E
    D -- "No" --> E["Routing engine: plan routes (waits for a transit table upload if none)"]
    E --> F{"Any lane infeasible?"}
    F -- "Yes" --> H2["Human: decline or override lane"]
    H2 --> G
    F -- "No" --> G["CHECKPOINT 1: approve route plan"]
    G --> I["Email: one pricing request per RFP, lane references inside"]
    I --> PR
    PR --> K["Parse pricing reply: table or LLM"]
    K --> L{"Every lane priced?"}
    L -- "No" --> N["Human: send follow-up for missing lanes, or enter prices"]
    N --> PR
    L -- "Yes" --> O["LLM: draft quote with proposal reference"]
    O --> P["CHECKPOINT 2: approve quote"]
    P --> Q["Email: quote to shipper; record sent time"]
    Q --> SR2
    SR2 --> S["LLM: classify decision"]
    S --> U{"Proposal reference present and intent clear?"}
    U -- "No" --> CL["Human approves clarification"]
    CL --> Q2["Email: clarification request"]
    Q2 --> SR2
    U -- "Yes" --> V{"Intent?"}
    V -- "Question" --> ANS["Human answers shipper"]
    ANS --> SR2
    V -- "Reject" --> REJ["Record rejection; reason if given"]
    V -- "Accept" --> W["Kickoff meeting and SQL write"]
    W --> KA["Human: approve kickoff time; invite sent"]
```

## 12. Human checkpoints

| Checkpoint | When | Reviewer sees | Actions available | Blocks |
|---|---|---|---|---|
| Inbox review | Triage is low confidence, or a reference came from the wrong sender | Full email, headers, attachments, label, confidence, threshold, reasoning, evidence | Label as RFP, pricing reply, shipper reply, or other; pick the lane or proposal it belongs to | Processing of that email |
| Column mapping review | An import's headers aren't mapped with confidence | Original headers, sample values, proposed mapping with reasoning | Confirm, correct any column, or reject the file | Using that file's rows |
| New shipper review | Sender matches no approved shipper | Prefilled form: name, address, domain, parsed lanes, spam and authentication signals | Approve as new shipper, link to an existing shipper, or block the sender | Everything for that RFP, including any email |
| Requirement confirmation | Requirement parser is ambiguous, or the LLM and keyword rules disagree | Raw text, proposed services, notes, the disagreement | Confirm, edit services | Route planning for that lane |
| Transit table required | Routing starts and the transit graph is empty (no valid transit table) | What is missing | Upload a transit table on the Imports page, or re-validate one in Settings | Route planning for every waiting RFP |
| Lane override | Lane is infeasible | Reason, nearest partial routes | Decline lane, or accept a partial route | Pricing for that lane |
| CHECKPOINT 1: Route plan | All lanes routed or declined | Selected route per lane, unmet services, priority and max-legs settings used | Approve, edit a route, decline a lane, re-plan with current settings, or close the RFP | Pricing requests |
| Pricing review | Reviewer chooses to enter prices, or follow-ups run out | Missing and unclear lanes, last price and reply text | Enter a price per ton, or decline the lane | The quote draft |
| CHECKPOINT 2: Quote | Quote drafted | Full quote email and prices | Approve, edit text or price, reject | Sending to shipper |
| Clarification approval | Shipper's reply has no proposal reference, or an unclear decision | Shipper's reply, the drafted clarification | Approve, edit, or skip | Sending the clarification |
| Shipper question | Reply classified as question | Shipper's question | Answer (drafted by agent, edited by human), or don't send | Acceptance |
| Kickoff approval | Proposal accepted and stored | Meeting time, attendees | Send the invite, change the time, or don't send | The calendar invite |

Every pending checkpoint is shown on its RFP page with a "Needs you" marker and a form for that checkpoint type. The navigation and status bar count everything waiting on a person, and a warning appears when approving would send email while the app mailbox isn't configured.

## 13. Agent Orchestration panel

The panel is the main way reviewers see what the system is doing.

- **Timeline:** one row per step, showing time, agent or human, node, action, and status (running, waiting for human, done, error).
- **Source and reasoning:** each row shows the source it used (a specific email, a span of its text, a file and column, a table row, or a human decision), the reasoning, the evidence, and the confidence against the threshold. LLM rows also show the model and parameters used.
- **Waiting indicators:** a clear marker wherever the graph is paused at a checkpoint or waiting for a reply.
- **Per-RFP and per-lane filters:** show the steps for one RFP, or one lane within it.
- **Developer link:** each step links to its Langfuse trace, for developers only. Without Langfuse it shows the trace ID and the local log file to search.

Steps come from the `agent_step` table and are pushed over WebSocket.

The panel is docked on the right of every page, focused on the RFP in view (or one lane, after clicking it), the inbox, or all activity. A full Orchestration page shows the same timeline with RFP, lane, node, and status filters.

- **Expanded or collapsed:** expanded, it is the full timeline on the right. Collapsed, it is a thin bar at the bottom of the page with the latest step (node, status, reasoning), `⚑N` threads waiting for a person, and how long ago. The choice is kept in the browser. Both states link to the full page, where the docked panel is hidden.

### 13.1 RFP workflow progress

Each RFP page opens with a **Workflow progress** card that shows where the run is, in the style of a Step Functions execution graph.

- **Pipeline (default):** nine stages left to right: Intake, Shipper review, Requirements, Route planning, Route approval (CP1), Pricing, Quote & send (CP2), Shipper decision, Kickoff. Each shows its status and a one-line summary (for example `2/5 routed, 3 infeasible` or `3/5 lanes priced`). Loops are counters: pricing follow-ups sent, and clarifications or answers sent to the shipper.
- **Stage cards:** each stage has a header coloured by status and a white body with a status tag, the summary, and any loop counter. Clicking **Intake** shows the shipper's original email with its attachments, each viewable and downloadable as in the Inbox (§8.12). The page has no separate Original request card.
- **Full flowchart (toggle):** starts at a "Shipper emailed an RFP" box (sender, time, subject), then every graph node with the graph's own edges and branch labels (`replan`, `followup`, `accept`, `reject`, …), drawn with React Flow on a white background (forced light, whatever the OS theme) with black arrows. The path the run took is solid; untaken branches are dashed; each node shows how many steps it recorded; every exit to the end is its own End marker.
- **Statuses:** pending, running, waiting for a person (amber, "Needs you"), waiting for an email reply, done, error (red), stopped (the run ended here early, such as a blocked sender), and skipped.
- **Blockers:** stages that need a person or have failed are also listed as buttons above the graph, below the status legend.
- **Decisions so far:** a trail (o──o──o) of decided checkpoints in time order, with who decided and any note, ending in a "Next" marker for who acts next: you (pending checkpoint or a failed run), the pricing team, the shipper, the agent, or nobody once finished.
- **Drawer:** clicking a stage or node opens a side drawer with the stage's summary and timings, the error with a **Retry** button, the pending checkpoint form, the stage's nodes, and its agent steps.
- **Source of truth:** `GET /rfps/{rfp_ref}/progress` derives all of this from what is already stored: the RFP's `agent_step` rows, its pending checkpoints, `rfp.waiting_on`, and the LangGraph thread state (the next node, which is also the failed node after an error). The runner now records the failed node on its error step. The logic is a pure function, `ai_workflows/graphs/progress.py`, with its own tests. The card refreshes on every live step for the RFP.

## 14. API surface

Request and response models are in `models/api/request/` and `models/api/response/`, one module per endpoint.

| Method | Path | Request model | Response model | Purpose |
|---|---|---|---|---|
| POST | `/imports` | `ImportFileRequest` | `ImportJobResponse` | Upload a CSV or Excel file and start mapping |
| GET | `/imports` | none | `list[ImportJobResponse]` | Recent imports |
| GET | `/imports/{import_id}` | none | `ImportJobResponse` | Import status, mapping, and validation errors |
| POST | `/imports/{import_id}/mapping/decision` | `MappingDecisionRequest` | `ImportJobResponse` | Choose the sheet, confirm or correct the column mapping, or reject the file; resumes any RFP waiting on it |
| GET | `/inbox` | none (filters as query params) | `InboxListResponse` | Emails by label and status |
| GET | `/inbox/{message_id}` | none | `InboxItemResponse` | One email with its triage, attachments, evidence, and threshold |
| POST | `/inbox/{message_id}/triage` | `ManualTriageRequest` | `ManualTriageResponse` | Human labels an email, links it to a reference, and processes it |
| GET | `/settings/route-priority` | none | `RoutePrioritySettingResponse` | Current route priority and available options |
| PUT | `/settings/route-priority` | `RoutePrioritySettingRequest` | `RoutePrioritySettingResponse` | Change route priority and maximum legs |
| GET | `/settings/transit-tables` | none | `TransitTablesResponse` | Uploaded transit-table files, newest first: flights, flights in use by the graph, valid or not, and who last changed it |
| POST | `/settings/transit-tables/{import_id}` | `TransitTableActionRequest` | `TransitTablesResponse` | Invalidate or re-validate one whole file; updates the database and the in-memory graph |
| POST | `/rfps` | `IngestRfpRequest` | `RfpResponse` | Start an RFP run from an import |
| GET | `/rfps` | none | `RfpListResponse` | RFPs in progress, by status |
| GET | `/rfps/{rfp_ref}` | none | `RfpDetailResponse` | RFP with lanes, references, status, and the original email's attachments |
| GET | `/rfps/{rfp_ref}/progress` | none | `RfpProgressResponse` | Stage pipeline and flowchart: each stage's status, blockers, errors, and the path taken (§13.1) |
| GET | `/rfps/{rfp_ref}/lanes/{lane_ref}` | none | `LaneDetailResponse` | Lane detail with candidate routes |
| POST | `/rfps/{rfp_ref}/checkpoints/{checkpoint_id}/decision` | `CheckpointDecisionRequest` | `CheckpointResponse` | Approve, edit, or reject; resumes the graph |
| GET | `/rfps/{rfp_ref}/proposal` | none | `ProposalResponse` | Proposal with sent time, last reply time, days waiting, and decision |
| POST | `/rfps/{rfp_ref}/shipper/decision` | `ShipperDecisionRequest` | `ShipperDecisionResponse` | Approve as new shipper, link to an existing one, or block; resumes the graph |
| GET | `/rfps/{rfp_ref}/steps` | none | `AgentStepListResponse` | Audit trail for one RFP (optional lane filter) |
| POST | `/rfps/{rfp_ref}/actions` | `RfpActionRequest` | none | Send a pricing follow-up, open the pricing review, or retry a run that stopped on an error |
| PUT | `/rfps/{rfp_ref}/kickoff` | `KickoffRescheduleRequest` | `ProposalResponse` | Reschedule the kickoff and send an updated invite |
| GET | `/rfps/{rfp_ref}/kickoff.ics` | none | calendar file | Download the invite |
| GET | `/steps` | none (filters as query params) | `AgentStepListResponse` | Audit trail across RFPs, for the full Orchestration page |
| GET | `/attachments/{attachment_id}` | none (`?inline=1` to view) | file | Download an email attachment; with `inline`, PDFs, images, and plain text are shown in the browser instead |
| GET | `/attachments/{attachment_id}/preview` | none (`?sheet=`) | `AttachmentPreviewResponse` | First 50 rows of a CSV or Excel attachment, and its sheet names |
| GET | `/config`, `/health` | none | JSON | Read-only settings for the UI; poller status |
| POST | `/dev/inject-email` | `InjectEmailRequest` | message ID | Development only (`DEV_EMAIL_INJECTION`): process a simulated inbound email |
| GET | `/shippers` | none | `ShipperListResponse` | Known shippers, their status, and their addresses |
| WS | `/rfps/{rfp_ref}/ws` | none | `AgentStep` stream | Live steps for one RFP |
| WS | `/inbox/ws` | none | `InboxChange` stream | Live inbox changes |
| WS | `/steps/ws` | none | every event | All steps and inbox changes; the UI's single live connection |

In the email paths, `{message_id}` is the stored email's numeric ID. The simulator talks to the email accounts directly, except in inject mode, which uses only `/dev/inject-email` and reads app data through the API.

## 15. Error handling

| Failure | Handling |
|---|---|
| LLM call fails or returns invalid structure | Retries up to `LLM_MAX_RETRIES`; if it still fails, the email, header, or node goes to a human |
| LLM confidence below threshold | Not used automatically; goes to Inbox review or column mapping review with the reasoning shown |
| Column can't be mapped with confidence | Import waits at column mapping review; no rows are used until a human confirms |
| Imported row fails validation | Shown to the user with the reason; the rest of the file is still usable |
| Reference from the wrong sender | Labeled `needs_review` with reason `reference_sender_mismatch`; never linked automatically |
| Email carries references for two different RFPs or proposals | Labeled `needs_review` with reason `multiple_references` |
| Pricing reply with no reference and no matching thread | Labeled `needs_review`; not accepted automatically |
| Shipper reply with no proposal reference, or unclear decision | Clarification request drafted; a human approves it before it is sent |
| Shipper reject or accept with no reason | Accepted; reason stored as null. No clarification. |
| Pricing reply missing a lane | The reviewer sends a follow-up for the missing lanes; after `PRICING_FOLLOWUP_MAX_ATTEMPTS`, the pricing review checkpoint opens |
| Pricing reply has an unclear price or unit | Flagged for a human; not guessed |
| Lane has no feasible route | Marked infeasible; sent to the override checkpoint |
| Email send fails | Node retries with backoff; after repeated failure, the run pauses and the reviewer is alerted |
| App mailbox not configured when an email must be sent | The run pauses with an error at that step; the reviewer sets up the mailbox and uses Retry |
| App address on a domain with no preset and no server settings, or invalid server settings | The poller starts disabled with the reason shown in the UI status bar; sending fails with the same reason |
| The mail server rejects a login or hits a limit | Poller stops, the audit trail records the error, and the reviewer is alerted |
| Anthropic API error or rate limit | Node retries with backoff; after repeated failure, the run pauses and the reviewer is alerted |
| Database write fails during acceptance | Transaction rolled back; proposal kept as "accepted, not stored" and the reviewer alerted |
| Sender matches no approved shipper | Run pauses at the new shipper review; nothing is sent |
| Backend restarts mid-run | LangGraph resumes from the last persisted checkpoint |
| WebSocket disconnects | Frontend reloads history and resubscribes |

## 16. Testing strategy

- **Routing engine:** unit tests on the transit table, including the disconnected FAI and ANC component, lanes with no direct flight, requirement matching, route-limit edge cases, and each route priority setting.
- **Transit graph:** newest-file-wins merging, additive uploads, invalidate and re-validate (database and graph), rebuilding from the database after a restart, and routing not re-reading the `flight` table.
- **Column mapping:** tests with the sample headers, with renamed headers, with reordered columns, and with headers that match no alias, checking that deterministic matches are used before the LLM.
- **Reference matching:** tests for a correct reference from the expected sender, the same reference from a marketing sender (must not match), two references in one email, a reply with no reference that matches by In-Reply-To, and a reply with nothing that matches.
- **Triage:** tests for each label, the threshold boundary (just below and just above), and the stored `threshold_used` on each triage row.
- **Shipper reply:** tests for accept with reference, reject with reason, reject with no reason (stored as null, no clarification), reply with no reference (clarification), and a reason that is absent from the text.
- **LLM nodes:** tests against recorded model responses, so results are stable. Each test checks that the output validates against its Pydantic class and includes evidence spans.
- **Audit trail:** a test that every `agent_step` row has a non-empty source and reasoning, and that LLM rows record the model and parameters.
- **Waiting time:** a test that the UI value for days waiting uses the last message sent to the shipper, and resets when a clarification is sent.
- **Email:** a round-trip test that sends from the app account, has the simulator reply, and checks the reply is read, matched by reference, and stored once.
- **Concurrency:** two RFPs running at the same time, with their pricing replies arriving interleaved, each ending with its own lanes priced and no cross-talk.
- **Shipper discovery:** tests for an exact address match, a new address on a known domain (suggestion only), an unknown sender pausing the run, a blocked sender being ignored, and a failed SPF result appearing as a warning.
- **Graph:** tests that run the graph through each checkpoint and resume it, and that check no email is sent without a recorded approval.
- **End to end:** one lane, then the full 100-lane sample, with the simulator playing the pricing team, the shipper, and other senders, and including a renamed-column spreadsheet.
- **Observability:** a test that confirms each run produces a trace with the expected spans; with no Langfuse keys, that the local log is written as JSON lines, rotates by size, survives an unwritable folder, and takes over when Langfuse fails.
- **Simulator:** every scenario parses and renders, and simulator-driven tests run an RFP from the inject transport to acceptance against the API.
- **Frontend:** unit tests (Vitest) for the formatting and live-merge helpers; type check and production build in CI.

**Linting and CI.** pre-commit runs on every commit: whitespace and file checks, ruff (lint and format) and mypy for Python, and Prettier, ESLint, and tsc for the frontend. GitHub Actions runs on every push and pull request to `main` with three jobs: the same pre-commit hooks on all files, the Python tests, and the frontend type check, lint, format check, tests, and build. CI only; nothing is published.

## 17. Build plan for the submission

Priority order, aiming for a working end-to-end path first:

1. Email round trip: app and pricing accounts, app password setup, a script that sends and reads one email. Do this first, because it depends on the mail provider and cannot be fixed later.
2. uv workspace, Pydantic models for the domain and API, the `LlmDecision` base, settings loaded from `.env`, and the SQLModel tables.
3. Routing engine and transit table loader, with tests. This is pure code and has no dependencies on the rest.
4. File import with deterministic header matching, validation, and tests.
5. Reference codes and reference matching, with the expected-sender rule and tests.
6. Inbox triage: deterministic rules first, then the Anthropic-backed LLM with confidence and threshold.
7. LLM column mapping for unmatched headers, with the mapping review checkpoint.
8. Requirement parser (keyword rules, then LLM) and route planner for the sample RFP, through LangGraph.
9. Pricing request emails, the simulator, reply parsing, and the pricing loop.
10. Quote drafting with the proposal reference, and both checkpoints in the React UI.
11. Shipper reply handling, waiting time in the UI, and the inbox review page with manual triage.
12. Shipper discovery and the new shipper review form, then clarification requests, kickoff, and SQL write.
13. Agent Orchestration panel, driven by `agent_step`.
14. Langfuse tracing added to each node once the flow works.

Anything not reached by the deadline is documented as future work in this doc rather than left half-built.

## 18. Risks

| Risk | Mitigation |
|---|---|
| LLM misreads a requirement, and the quote promises a service that cannot be delivered | Deterministic matching against the transit table, plus a human checkpoint before sending |
| LLM mislabels an email or maps a column wrongly | Confidence threshold, evidence spans, and human review; nothing is acted on automatically at low confidence |
| Column names vary so much that mapping fails often | Alias list first, LLM second, human confirmation last; mapping is stored and reusable for later files from the same sender |
| A marketing or spam email quotes a real reference code to look legitimate | Expected-sender rule (D10); the reference alone never links an email |
| Shippers or pricing teams drop the reference code from their replies | Threading fallback, then review queue; clarification requests for shippers, human review for pricing |
| Reference codes are lost when mail clients strip subjects or headers | Codes appear in subject, header, and footer; threading headers are a fallback |
| Several RFPs interleave and their state gets mixed | One LangGraph thread per RFP, keyed by RFP reference; concurrency test in section 16 |
| Shippers don't reply for a long time, and the app shows no progress | Waiting time shown in the UI; a human decides whether to chase |
| Anthropic rate limits or cost slow down a demo | Deterministic steps run first; LLM calls are limited to the cases listed in D1; model is set in `.env` so a cheaper model can be swapped in |
| The mail provider blocks, limits, or spam-filters the demo | Test the round trip first (`scripts/simulator/roundtrip.py`, which checks the spam folder too); switch to accounts on another provider in `.env` if needed; the simulator's inject transport writes inbound emails directly into the app without a mailbox |
| Many integrated tools (React, FastAPI, LlamaIndex, LangGraph, Langfuse, Anthropic) plus email and PostgreSQL take longer than the deadline | Build plan order above; start with the email round trip and the routing engine, which have no dependencies on the rest |
| Langfuse or PostgreSQL does not run locally | Confirm Docker Compose starts both before writing any agent code |
| Spam or spoofed RFPs reach the review queue | Authentication and spam signals on the review form; no reply is sent until a human approves the sender |
| Audit trail grows large with full email text | Store the raw email once in `email_message`; `agent_step` holds only references and evidence spans |
| Scope exceeds the deadline | Build-plan order above; document the rest |

## 19. Assumptions and open questions

All assumptions are listed here. Items marked **(open)** need an answer from the client or the interviewer. Items marked **Decided** are working choices for this build and can be changed.

| # | Topic | Working assumption | Status |
|---|---|---|---|
| A1 | Pricing request scope | One pricing email per RFP, listing every lane (route and requested services as context) with its lane reference. Replies may be partial; per-lane state is kept in the database and the latest price per lane wins. | Decided for this build (v0.6); (open) per lane vs. per leg |
| A2 | Route limits | Maximum legs is a UI setting, default 2 (1 to 4). | Decided for this build (v0.6) |
| A3 | Connection time | The transit days in the table are treated as the leg's own time, including ground handling. Connections add no extra time, and no buffer is modeled. A per-connection buffer, default zero, can be added later. A route's total transit is the sum of its legs. | Decided for this build; (open) confirm with the client |
| A4 | Route priority default | Fewest legs, then shortest total transit time. Changeable in the UI. | Decided for this build |
| A5 | Lowest-cost priority | Listed as an option but disabled until cost data is imported. | Decided for this build |
| A6 | Partial service availability | Lane goes to the lane override checkpoint, where a human declines it or accepts the nearest partial route; the quote then states the unmet services. | Decided for this build; (open) confirm with the client |
| A7 | Shipper decision format | The shipper replies to the proposal email, quoting the proposal reference, with accept or reject. A reason is optional and may be absent. A clarification is requested only when the reference is missing or the decision is unclear. | (open) Confirm the shipper accepts this format |
| A8 | Shipper reason | Nullable. Extracted from the reply's text with evidence; if the reply gives none, the reason is stored as empty. | Decided for this build |
| A9 | Waiting time | Measured in calendar days from our last message to the shipper, with the last reply time shown beside it. Shown only; no reminders are sent. | Decided for this build |
| A10 | Currency and units | USD per metric ton. | (open) |
| A11 | Tech stack | React frontend, FastAPI backend, LlamaIndex for LLM calls with Anthropic models, LangGraph for orchestration, Langfuse for observability. Spring Boot is dropped. | (open) Confirm Spring is dropped |
| A12 | Python tooling | uv, with one workspace and one lockfile for all Python packages. | Decided for this build |
| A13 | LLM configuration | Anthropic API key, model name, temperature, token limit, and retry count are set in `.env`. Each call records the model and parameters it used. | Decided for this build |
| A14 | Deterministic first | Routing, validation, matching, and rule-based triage and keyword extraction run in code. The LLM is used only where language or an unfamiliar layout must be understood. | Decided for this build |
| A15 | Confidence threshold | `TRIAGE_MIN_CONFIDENCE` in `.env`, default 0.85, tuned after testing. Not editable in the UI. Each triage and mapping decision records the threshold used. | Decided for this build; tune after testing |
| A16 | Imported files | CSV and Excel files may use any column names. Known aliases are matched first, the LLM maps the rest, and a human confirms anything uncertain. The same process applies to RFPs, transit tables, pricing replies, and email attachments. | Decided for this build |
| A17 | Import sheets | Excel files with more than one sheet ask the user to pick the sheet. | Decided for this build |
| A18 | Pricing team address | One address. | Confirmed by the client |
| A19 | Email accounts | Two free Yahoo Mail accounts: the app's inbox and one pricing team address, each with an app password over SMTP and IMAP. Servers are picked from each address (section 8.9). Shippers have no configured account; they are discovered from the inbox. | Decided for this build; verify the setup before Monday |
| A20 | Simulated parties | The pricing team (over its real mailbox or inject), shippers, and marketing or unknown senders (inject only) are played by a simulator script with presaved emails. A tester can also act as a shipper by emailing the app inbox from any mailbox. | Decided for this build |
| A21 | Shipper identity | A shipper is identified by its sender address, and a human approves each new one. Domain matches are suggestions only. | Decided for this build |
| A22 | Inbox scope | The inbox is general purpose and may receive mail unrelated to RFPs. Mail that isn't an RFP, pricing reply, or shipper reply is labeled `other` and shown to a human. | Decided for this build |
| A23 | Reference codes | Every RFP, lane, and proposal has a unique reference code included in every email we send. Format: `RFP-` plus four random characters; lanes add `-L` and a number; proposals use `PRP-`. Replies must carry the code to be matched automatically. | Confirmed by the client |
| A24 | Langfuse hosting | Langfuse Cloud, free tier, and optional. Without keys (or if Langfuse fails), traces go to a rolling local JSON log in `logs/`. | Decided for this build (v0.6 Cloud; v0.7 optional with local log) |
| A25 | Route data | Routing uses only the transit table we're given. No live schedules or cost data. | Decided for this build |
| A26 | LLM model | `claude-sonnet-5-5` by default, effort `medium`; changeable in `.env`. | Decided for this build |
| A27 | Transit table source | Uploaded in the UI only; no seeding. Uploads are additive, the newest file wins for a shared airport pair, and files can be invalidated or re-validated in Settings. RFPs wait at `transit_table_required` until a valid one exists. | Decided for this build (v0.9) |
| A28 | Kickoff time | Two days after acceptance at 10:00 UTC by default. A time proposed in the shipper's acceptance email overrides it, and the reviewer can change it at kickoff approval or reschedule later in the UI. The invite is sent only after approval. | Decided for this build |
| A29 | Pricing follow-up | Sent only when a reviewer clicks "Send follow-up"; it lists only the missing lanes. After two follow-ups, the pricing review checkpoint opens. | Decided for this build |
| A30 | Outbound email without a mailbox | Not supported: there is no development outbox. Inject mode covers inbound mail only. | Decided for this build |
| A32 | Mail provider | Yahoo Mail. There is no provider setting: servers are picked from each account's address domain, with `.env` overrides for other domains; no code changes.  OAuth-only providers are future work. | Decided for this build (v0.7) |
| A31 | Lane references | Created at ingest, so every lane has its reference from the start; registered as pricing references after Checkpoint 1. | Decided for this build |

## 20. Change log

**v0.9 (2026-12-05): in-memory transit graph, attachments on the RFP, UI polish.**

- **Transit graph (§7.5, A27):** routing reads an in-memory graph built from the database at startup and updated on every upload, instead of reading the `flight` table for each run. Uploads are now additive (before, a new transit table replaced the old one). For the same airport pair, the newest file wins. Settings lists every uploaded file and can invalidate or re-validate it (new `GET`/`POST /settings/transit-tables`). Existing databases need no migration: tables replaced under the old behaviour show as invalidated and can be re-validated.
- **Attachments (§8.12, §13.1):** the original email's attachments show in the Intake stage of the RFP progress drawer. CSV and Excel files preview as a table, PDFs and images open in a tab, and every file downloads (new `/attachments/{id}/preview`, `?inline=1`).
- **Reference footer (§8.5):** outgoing emails now say to either reply to the same email or keep the reference in the subject of a new email.
- **UI:** every dropdown is a type-to-search combobox. The left menu collapses to icons (kept in the browser).

**v0.8 (2026-12-05): AirQuote, workflow graph, collapsible panel, Langfuse SDK 5.**

- **Name and license:** the app is called AirQuote, with its logo as the browser tab icon and in the sidebar. It is licensed under PolyForm Noncommercial 1.0.0; commercial use needs a license from the owner (`LICENSE.md`).
- **Workflow progress (§13.1):** a stage pipeline on each RFP page, with a full flowchart toggle and a details drawer per stage; new endpoint `GET /rfps/{rfp_ref}/progress`.
- **Orchestration panel (§13):** collapses to a summary bar at the bottom; the full page stays.
- **Status bar:** shows only what needs attention: items waiting on a person, the email poller, and the transit table. The model, tracing, and threshold badges are gone (a missing Anthropic key is still flagged).
- **Resilience:** the LangGraph checkpoint pool checks connections before use, so a database restart no longer leaves the API failing.
- **Langfuse (§7.3, A24):** two fixes for traces not arriving.
  - `LANGFUSE_BASE_URL` is accepted as well as `LANGFUSE_HOST`. Before, a `.env` using `LANGFUSE_BASE_URL` fell back to the EU host and US keys were refused.
  - Upgraded to Langfuse SDK 5 (OpenTelemetry). SDK 2 sent to an ingestion API that Langfuse Cloud has retired.
  - Keys are checked at startup, and a refusal is shown in the status bar instead of failing silently.

**v0.7 (2026-12-05): Yahoo Mail and provider-neutral email.**

- **Provider:** the default mail provider is Yahoo Mail, replacing Gmail (A19, A32).
- **Code:** the email adapter is provider-neutral.
  - `SmtpSender` and `ImapReader` replace the Gmail classes.
  - Every provider detail lives in `integrations/email/config.py`: presets, the domain table, and `.env` overrides.
  - There is no `EMAIL_PROVIDER` setting. Each account's servers come from its address domain (`provider_for`, `mail_server(address)`).
  - The spam folder is found from server flags.
- **Switching provider:** put new addresses and app passwords in `.env` (section 8.9).
- **Status:** `/config` reports the app account's provider, and the UI status bar shows it.
- **Simulator:** `--via gmail` is renamed `--via email`.
- **Tracing (A24, §7.3):** Langfuse is optional. Without keys, or when Langfuse fails, traces go to a rolling local JSON log (`logs/traces.log`, 10 MB × 5 files by default). The UI status bar shows which is in use.

**v0.6 (2026-12-05): decisions made while building.** Each is reflected in the sections above.

- **Pricing (A1):** one email per RFP instead of one per lane; partial replies; latest price per lane wins; reviewer-triggered follow-ups for missing lanes only; new `pricing_review` checkpoint.
- **Requirements (D1):** the LLM reads every lane in batches of about 20, with keyword rules as a cross-check, because keyword-first parsing missed phrasing such as "between 2 and 8 degrees C".
- **Routing (A2):** maximum legs is a UI setting next to route priority, default 2.
- **Checkpoints:** added `transit_table_required`, `pricing_review`, and `kickoff_approval`; CP1 gained re-plan and close.
- **Kickoff (A28):** default time, shipper-proposed time, approval before the invite, UI reschedule.
- **Langfuse (A24):** Cloud instead of self-hosted; optional project ID for trace links.
- **LLM calls (§7.2):** native structured output through LlamaIndex `chat()`, an effort setting, and temperature sent only where accepted; model `claude-sonnet-5-5`.
- **Persistence:** the database engine and repositories live in `ai_workflows/persistence` so `ai_workflows` never imports `backend`.
- **Simulator (§8.8):** moved to `scripts/simulator/`, with scenarios split by sender (pricing replies in their own folder), plus an inject transport through a dev-only endpoint.
- **Outbound email (A30):** a real mailbox is required for sending; no development outbox.
- **Email accounts (A19):** no test shipper or other-sender accounts in `.env`; shippers come only from the inbox, and the simulator injects their mail.
- **Frontend:** React, TypeScript, Tailwind, and React Query; the orchestration panel is docked on every page and also has a full page.
- **Quality gates (§16):** pre-commit (ruff, mypy, ESLint, Prettier, tsc) and GitHub Actions CI on push and pull request to `main`.
