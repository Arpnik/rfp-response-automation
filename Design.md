# Design Doc: RFP Response Automation (AirQuote)

**Status:** v0.10, as built (section 20 lists changes made while building)
**Owner:** Arpnik
**Last updated:** 2026-12-07

Section numbers and the D/A codes below are cited in code comments, so they stay stable.

---

## 1. Summary

AirQuote helps an air-freight client's RFP Response Team turn a shipper's Request for Proposal into a routed, priced quote.

- **Code does the deterministic work:** file reading, column matching, validation, reference matching, and routing over the client's transit table.
- **Claude does the language work:** labelling unclear emails, reading requirements, prices and shipper replies, and drafting emails.
- **People approve every consequential decision,** and anything the agents can't decide with confidence.

The client's inbox is general purpose: RFPs, pricing replies, shipper replies, marketing and anything else. Every email is triaged. Several RFPs can run at once, linked by reference codes that appear in every email we send. An **Agent Orchestration panel** shows each agent step to reviewers; Langfuse (or a local trace log) records every LLM call for developers.

## 2. Goals and non-goals

**Goals**

- Import RFPs, transit tables and pricing replies from files (CSV, Excel, `.txt`, `.docx`, PDF) or email text, whatever the column names.
- Triage every inbound email: RFP, pricing reply, shipper reply, other, or needs review.
- Route each lane deterministically over the transit table, including multi-leg routes; flag lanes that can't be served.
- Request prices by email (one email per RFP) and read replies that may arrive in parts.
- Draft a quote per RFP: route, services met and not met, price per ton, and a proposal reference; ask the shipper to accept or reject.
- Read the shipper's decision; on acceptance, store the proposal in SQL and send a kickoff invite.
- Discover shippers from incoming mail; a person approves each new sender.
- Record the source and reasoning of every agent step, and show it live.
- Let the user set route priority, maximum legs and auto mode in the UI.

**Non-goals (this version)**

- Paid email infrastructure, or OAuth-only providers (Outlook, Microsoft 365).
- Live schedules, capacity or cost data.
- Multiple teams, user accounts or roles.
- Automatic replies to `other` mail, or reminders to shippers who don't reply.
- A shipper portal; shippers reach the app only by email.

## 3. Configuration

**`.env` (developer, never committed; restart to apply).** Full list with defaults in the README, section 3.

| Setting | Purpose |
|---|---|
| `ANTHROPIC_API_KEY`, `LLM_MODEL`, `LLM_EFFORT`, `LLM_MAX_TOKENS`, `LLM_MAX_RETRIES`, `LLM_TEMPERATURE` | Claude access and call parameters. Default model `claude-sonnet-5-5`, effort `medium`. Temperature is sent only to models that accept it. |
| `TRIAGE_MIN_CONFIDENCE` | Below this (default 0.85), an LLM answer goes to a person |
| `APP_EMAIL`, `APP_EMAIL_PASSWORD` | The app's inbox (address and app password) |
| `PRICING_EMAIL`, `PRICING_EMAIL_PASSWORD` | Pricing team address; the password is used only by the simulator |
| `EMAIL_SMTP_*`, `EMAIL_IMAP_*`, `EMAIL_SPAM_FOLDER` | Optional server overrides for a domain with no preset (§8.9) |
| `EMAIL_POLL_SECONDS`, `EMAIL_POLLER_ENABLED` | Inbox polling (default 30 s) |
| `DEV_EMAIL_INJECTION` | Dev only: lets the simulator inject inbound mail |
| `PRICING_FOLLOWUP_MAX_ATTEMPTS` | Follow-ups before pricing review opens (default 2) |
| `DATABASE_URL`, `STORAGE_DIR` | PostgreSQL; where raw emails, attachments and `.ics` files are kept |
| `LANGFUSE_*`, `TRACE_LOG_*` | Optional Langfuse Cloud; otherwise a rolling local trace log (§7.3) |

Each LLM call records the model and parameters it used.

**UI settings (stored with who changed them and when).**

| Setting | Default | Options |
|---|---|---|
| Route priority | Fewest legs, then shortest transit | Or shortest transit, then fewest legs. *Lowest cost* is listed but disabled (no cost data, A5). |
| Maximum legs per route | 2 | 1 to 15. Applies the next time routes are planned. |
| Auto mode | Off | Skips three reviews when there is no doubt (§12.1) |
| Transit tables | Every upload valid | Invalidate or re-validate a whole uploaded file (§7.5) |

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
│   integrations/email: SmtpSender, ImapReader     │◄─► Mail provider (from the address; Yahoo)
└──────────────────────────────────────────────────┘
models: every Pydantic and SQLModel class, imported by all Python packages
scripts/simulator: plays the pricing team, shippers and other senders
```

- Inbound mail is read by the poller, stored once, triaged, and starts or resumes an RFP thread.
- Outbound mail always goes through the outbox, which adds reference markers and stores the message.
- A human decision is saved on its `checkpoint` row first; only then is the thread resumed.
- Every node writes `agent_step` rows, pushed live to the UI and traced.

### 4.1 Components

| Component | Technology | Responsibility |
|---|---|---|
| Frontend | React, TypeScript, Tailwind, React Query, React Flow | Inbox, imports, RFP pages with checkpoint forms, settings, orchestration panel |
| Backend API | FastAPI | REST, WebSocket, starting and resuming runs, email poller |
| Orchestrator | LangGraph (Postgres checkpointer) | Node order, human checkpoints, persisted state |
| LLM layer | LlamaIndex + Anthropic | Every LLM call, returning a Pydantic object with confidence, reasoning and evidence |
| File import, triage, reference and shipper matching, routing | Python, deterministic | Code first; LLM only where noted in D1 |
| Email | Standard SMTP and IMAP; provider presets | Send from and read the app inbox |
| Calendar | `.ics` file | Kickoff invite |
| Observability | Langfuse Cloud (optional) or rolling JSON log | Traces for LLM calls, nodes and email actions |
| Database | PostgreSQL via SQLModel (SQLite in tests) | All app data, audit trail, checkpoints |
| Runtime | Docker Compose | Postgres, backend, frontend (nginx) |
| Quality gates | pre-commit, GitHub Actions | ruff, mypy, ESLint, Prettier, tsc, tests |

### 4.2 Dependency direction

```
frontend  ──HTTP/WS──▶  backend  ──imports──▶  ai_workflows  ──imports──▶  models
                           └──────────────────imports───────────────────────▲
```

- The frontend never imports Python. The backend holds no agent logic.
- `ai_workflows` holds the graph, LLM calls, tools, integrations and persistence, so it never imports `backend`.
- `scripts/` drives the running app from outside; nothing imports it.
- `models` imports nothing from the other folders.

### 4.3 Design decisions

**D1. Deterministic first; LLM only where language is needed.**

| Work | Method |
|---|---|
| Routing, transit table loading, value validation, reference and sender checks, shipper matching | Deterministic |
| Column mapping | Alias rules first; LLM only for unmatched headers |
| Email triage | Rules first; LLM only when they don't decide |
| Lane requirements | LLM for every lane (batches of ~20), with keyword rules as a cross-check; disagreement goes to a person. (Keyword-first missed phrasing like "between 2 and 8 degrees C" on 7 of 100 sample lanes.) |
| Lanes from text with no table, pricing replies without a table, shipper replies, email drafts | LLM, structured output |

**D2. LangGraph orchestrates; LlamaIndex makes LLM calls.** No node parses free text itself.

**D3. Human checkpoints are LangGraph interrupts.** State is persisted in Postgres; the decision resumes the graph at the exact point it stopped. Waiting for an email works the same way.

**D4. One graph thread per RFP,** keyed by the RFP reference, so RFPs never mix state.

**D5. Every agent step records its source and reasoning:** the email, text span, file cell or human decision it used; the evidence; confidence and threshold; or the rule applied.

**D6. All models are Pydantic, in `models/`.** Tables use SQLModel, so one class is both schema and table.

**D7. People gate what leaves the building.** Nothing goes to a shipper without a recorded approval (quote, clarification, answer, kickoff invite), and an unapproved sender never receives a quote. The pricing request is sent after Checkpoint 1; in auto mode that checkpoint is skipped only when every lane routed cleanly (§12.1).

**D8. Email is the only channel to other parties,** so the simulator and the real flow are identical.

**D9. Shippers are discovered, not configured.** An unknown sender creates a pending shipper for a person to approve, link or block.

**D10. A reference code is not enough on its own.** A reply matches a reference only if it comes from the sender expected for it: prices from the pricing address, decisions from that shipper's approved address. Otherwise it goes to a person.

### 4.4 Real-time updates

The UI keeps one WebSocket (`/steps/ws`) carrying every event; each refreshes the affected views, and the orchestration panel filters to the RFP, lane or inbox in view. On disconnect it reconnects with backoff and reloads from REST.

## 5. Project structure

```
rfp-response-automation/
├── pyproject.toml, uv.lock          uv workspace (backend, ai_workflows, models); one lockfile
├── .pre-commit-config.yaml, .github/workflows/ci.yml
├── frontend/                        React + TypeScript (pages/, components/, api/, lib/); Dockerfile, nginx.conf
├── backend/app/                     main.py, poller.py, manage.py, routes/, services/, realtime/; tests/
├── ai_workflows/
│   ├── graphs/                      rfp_graph.py, runner.py, progress.py
│   ├── nodes/                       one module per node (§7.4)
│   ├── llm/                         client and prompts/*.txt (versioned)
│   ├── persistence/                 engine, sessions, repositories
│   ├── tools/                       routing/, imports/, requirements/, triage/, references/, shipper_matching/
│   ├── integrations/                email/ (config.py presets, SMTP, IMAP, inbox, outbox), calendar/
│   ├── observability/               tracing, agent_step recorder, event bus
│   └── tests/
├── models/                          config/, domain/, imports/, db/, llm/, events/, workflow/, api/{request,response}/
├── scripts/simulator/               scenarios/{pricing,shipper,other,suites}/, roundtrip.py
├── data/                            mock workbook; samples/ with test files and a guide
└── docker-compose.yml
```

**Rules:** every Pydantic model lives in `models/`; API models are one module per endpoint; every LLM output class extends `LlmDecision`; prompts are text files in `ai_workflows/llm/prompts/`; Python runs through `uv`; the frontend uses Node 22 and npm.

## 6. File import and column mapping

### 6.1 Canonical fields

| Dataset | Fields |
|---|---|
| Shipper RFP lanes | origin, destination, tons, max transit days, requirements text (optional) |
| Transit table | origin, destination, transit days, available services |
| Pricing reply | lane reference (or origin and destination), price per ton, currency |

### 6.2 Steps

1. **Read (deterministic).** CSV, Excel (pick a sheet if several), delimited `.txt`, or a table inside `.docx` or PDF (`pdfplumber`, no AI). The original is stored with its hash.
2. **No table?** An RFP written as text (email body, letter, `.txt`/`.docx`/`.pdf`) goes to Claude (`LaneTextExtraction`); a person confirms the lanes next to the text. A pricing letter is read by Claude as a pricing reply.
3. **Match headers (deterministic).** Headers are normalised and compared with known aliases (`Origin (airport)`, `From`, `Origin` → origin).
4. **Map the rest with the LLM** (`ColumnMapping`): field, confidence, reasoning, and the sample values used. A proposal, not a decision.
5. **Check the mapping.** Used automatically only if every field meets the threshold and no field is mapped twice; otherwise a person confirms or corrects it.
6. **Validate values (deterministic).** Numbers for tons and days; 3-letter airport codes; services from the fixed list. Failing rows are reported with the reason, never dropped silently.
7. **Store** the `import_job` with the mapping, how each column was mapped (alias, LLM, human) and the threshold in force.

### 6.3 Where imports come from

- **Uploads:** RFPs and transit tables on the Imports page. Transit tables come only from uploads; each upload adds flights (§7.5). An RFP that reaches routing with none waits at `transit_table_required`.
- **Email attachments:** RFPs and pricing replies, processed the same way; viewable from the Inbox and the RFP's Intake stage (§13.1).
- **Free text:** when an RFP table has no requirements column, each lane's requirements come from the shipper's email body and any attached `.txt`/`.docx`/`.pdf`.

## 7. Agents, workflow, and LLM calls

### 7.1 LangGraph graph

Defined in `ai_workflows/graphs/rfp_graph.py`; state is `RfpWorkflowState` (`models/workflow/`).

```
ingest (file import, mapping, RFP and lane references)
  → [column_mapping_review] if any mapping is unsure
  → discover_shipper → [shipper_review] if no approved match
  → parse_requirements (LLM per batch + keyword cross-check)
  → [requirement_confirmation] if ambiguous or they disagree (auto mode: skipped when confident)
  → plan_routes (deterministic; [transit_table_required] until a table exists)
  → [lane_override] if any lane is infeasible
  → [route_plan_approval]  CHECKPOINT 1  (approve, edit, decline, re-plan, close; auto mode: skipped when every lane is clean)
  → create_lane_references → send_pricing_requests (one email per RFP: lane table + CSV)
  → await_pricing_replies
        ├─ "Send follow-up"  → send_pricing_followup (missing lanes only)
        ├─ "Enter prices"    → [pricing_review]
        └─ reply arrives     → parse_pricing_replies (Claude reads body + every attachment; latest price per lane wins)
  → check_all_lanes_priced (missing/unclear → wait; after max follow-ups → [pricing_review])
  → create_proposal_reference → draft_quote (LLM, then fact check)
  → [quote_approval]  CHECKPOINT 2
  → send_quote → await_shipper_reply → classify_shipper_reply (LLM)
        ├─ no reference or unclear → [clarification_approval] → send → wait
        ├─ question                → [answer_shipper] → send → wait
        ├─ reject                  → record_rejection → END
        └─ accept                  → kickoff_and_persist (one transaction)
                                     → [kickoff_approval] → send .ics → END
```

**Node rules**

- A node does one job, writes `agent_step` rows, and is idempotent: a resumed node re-runs from its start and skips work already stored.
- LLM calls go through LlamaIndex; email goes through the outbox.
- `send_quote` refuses unless the shipper is `active`.
- The backend saves a decision, then resumes the thread only if it is paused at that checkpoint. The poller resumes a thread only if it is waiting for that kind of email. Runs of one thread are serialised with a lock.

### 7.2 LLM calls with LlamaIndex

Every call:

1. Loads a versioned prompt from `ai_workflows/llm/prompts/`.
2. Calls Claude through LlamaIndex `chat()` with the Pydantic class's JSON schema as native structured output. (`structured_predict` is not used: it drops token usage and forces tool choice, which current Claude models reject.)
3. Validates the reply; retries up to `LLM_MAX_RETRIES` with the error. A failure, refusal or API error sends the input to a person.
4. Compares confidence with the threshold; below it, the result goes to review.
5. Records model, parameters, prompt version and output in `agent_step` and the trace.

**`LlmDecision`** (base of every output): `confidence` (0–1), `reasoning`, and `evidence` (exact quoted spans with their source and position).

| Output class | Used by | Extra fields |
|---|---|---|
| `ColumnMapping` (batch) | column mapping | header, field or none, samples used |
| `EmailTriage` | triage | label |
| `LaneTextExtraction` | RFPs with no table | lanes, or why none could be read |
| `RequirementExtraction` (batch of ~20) | parse_requirements | required and possible services (fixed enum), notes, ambiguous phrases |
| `PricingReplyExtraction` | parse_pricing_replies | per lane: reference, price per ton, currency, unclear flag and reason |
| `QuoteDraft` | draft_quote | subject, body, per-lane summary |
| `ShipperReplyClassification` | classify_shipper_reply | intent, proposal reference, reason, question, proposed kickoff time (all nullable but intent) |
| `ContactExtraction` | discover_shipper | sender name and company |
| `EmailDraft` | clarification, answer | subject, body |

Services enum: `STANDARD_GENERAL_CARGO`, `FRAGILE_HANDLING`, `DANGEROUS_GOODS`, `HIGH_VALUE_SECURITY`, `OVERSIZED_CARGO`, `TEMPERATURE_CONTROLLED_2_8C`.

### 7.3 Observability: Langfuse, or a local trace log

- One trace per RFP run, `session_id` = RFP reference. Nodes are spans; LLM calls are generations with model, prompt version, tokens and latency. Email, poll, import and triage actions are spans.
- Langfuse Cloud via SDK 5 (OpenTelemetry). Host from `LANGFUSE_HOST` or `LANGFUSE_BASE_URL`, matching the keys' region. Keys are checked at startup; a failure shows as `tracing_error` in `/config`.
- **Optional.** Without keys, or if Langfuse fails, the same events go to `TRACE_LOG_DIR/traces.log`: one JSON line per event, long fields cut at 20,000 characters, rotating at `TRACE_LOG_MAX_MB` with `TRACE_LOG_BACKUPS` files. If the folder can't be written, events go to the backend log.
- **Tracing never raises** into a node.

Langfuse is for developers; the orchestration panel (from `agent_step`) is for reviewers.

### 7.4 Nodes

| Node | Type | Output |
|---|---|---|
| `ingest` | Deterministic + import (LLM for unmatched headers or text-only RFPs) | RFP and lane references, lanes, import job |
| `triage_email` | Rules, then LLM | Label, confidence, threshold, reasoning |
| `discover_shipper` | Deterministic + `ContactExtraction` | Matched shipper, or pending shipper and review |
| `parse_requirements` | LLM per batch + keyword cross-check | Services and notes per lane |
| `plan_routes` | Deterministic (§7.5) | Candidate and selected routes per lane |
| `create_lane_references` | Deterministic | Lane references registered with the pricing address as expected sender |
| `send_pricing_requests`, `send_pricing_followup` | Email | One request per RFP; follow-ups list missing lanes only |
| `await_pricing_replies`, `parse_pricing_replies` | Poller; LLM reads the body and every attachment as text (spreadsheets as ` \| ` rows), with the full lane table | Prices per lane; latest wins; price must be > 0 |
| `pricing_review` | Human | Prices entered, or lanes declined |
| `create_proposal_reference`, `draft_quote` | Deterministic; LLM | Proposal reference; `QuoteDraft` checked against stored lane facts |
| `send_quote` | Email | Sent time and Message-ID |
| `classify_shipper_reply` | LLM + deterministic reference check | Intent, reference, reason |
| `request_clarification`, `answer_shipper` | LLM draft, email after approval | Sent email |
| `record_rejection` | Deterministic | Rejection with reason or null |
| `kickoff_and_persist` (+ `kickoff_approval`) | Deterministic, then human, then email | Proposal, lanes and kickoff in one transaction; `.ics` sent after approval |

### 7.5 Routing engine

`ai_workflows/tools/routing/`: no LLM, no I/O. Inputs: the transit graph, a lane (origin, destination, max days, required services) and the routing settings. Outputs: every candidate route, the selected route, and for an infeasible lane the reason and nearest misses.

**Transit graph (in memory).** An adjacency map, `airport → flights leaving it`, held once per backend process, so routing never reads the `flight` table.

- **Source of truth** is the database: each `flight` row belongs to one upload; `active` = that upload is valid.
- **Startup** builds the graph from every active flight; anything that reads it earlier loads it on first use.
- **Uploads add up.** A new table's rows are written to `flight`, then added to the graph.
- **Newest file wins** for an origin→destination pair covered by several valid uploads. Invalidate that file and the older flights come back.
- **Invalidate / re-validate** a whole file in Settings: database first, then graph. Re-validating resumes RFPs waiting at `transit_table_required`.
- **Consistency:** writers hold one lock and swap in a new immutable snapshot; a lane being routed reads one snapshot.
- **Chosen routes don't change;** new routing and re-plans use the current graph.
- **Per process:** one API process today; several would need a reload signal (future work).

**Path search: iterative-deepening DFS** (`enumerate_paths`). Finds every simple path (no airport twice) from origin to destination with at most *max legs* flights.

1. **Distances to the destination** (`_distances_to`). On the reversed graph, a breadth-first search gives the fewest legs from each airport to the destination, and Dijkstra the fewest days. Airports that can't reach the destination are never entered.
2. **One depth-first search per leg count.** For `k` from the fewest legs possible up to *max legs*, `walk` starts at the origin: take a flight, move to its airport, go deeper, and on a dead end step back and try the next flight. Only paths of exactly `k` legs are kept. Results come out shortest first, like a breadth-first search, while memory holds only the current path.
3. **Pruning before every step.** A flight is skipped if its airport is already on the path, if *legs used + fewest legs still needed > k*, or if *days used + fewest days still needed > max days*. Paths grow about 3.5× per extra leg, so cutting early is what keeps 15 legs fast.
4. **Caps:** 500 paths and 200,000 search steps per lane. Because short paths come first, a cap drops only the longest.
5. **Services first.** If the lane needs special services, the search runs first over flights offering all of them, then over all flights (for near misses). The fastest route and the fastest with every service (`fastest_path`) are always added, so the cap never hides the best route.

**Evaluate** (`evaluate_path`): total days = sum of legs (A3); a service is met only if **every leg** offers it (standard general cargo is on every flight); **feasible** = within max days and nothing unmet.

**Select.** Sort by the priority setting: (legs, days, path text) or (days, legs, path text). The path text breaks ties, so the same input always gives the same route. The first feasible route is selected; every candidate is stored as a `route` row so a reviewer can switch.

**Infeasible lanes.** The reason is one of: no path within the leg limit; every path too slow (with the fastest time); or on time but services missing (with the list). The three nearest misses (fewest unmet services, then smallest overrun, then priority) go to `lane_override`.

Each result records the rule, the settings and the uploads the graph was built from.

## 8. Email integration

### 8.1 Accounts

| Account | Role | Credentials |
|---|---|---|
| App | The client's inbox; the app reads and sends here | `APP_EMAIL`, `APP_EMAIL_PASSWORD` |
| Pricing | The pricing team, one address (A18) | `PRICING_EMAIL` (+ password for the simulator only) |
| Shippers, other senders | Anyone; discovered from the inbox (§8.10) | none |

Both accounts are Yahoo Mail by default, using app passwords.

### 8.2 Message flow

```
App ──SMTP──▶ Pricing            one pricing request per RFP, every lane with its reference
App ◀──IMAP── Pricing            price replies, possibly several, each covering some lanes
App ──SMTP──▶ Approved shipper   quote with proposal reference; asks for accept or reject
App ◀──IMAP── Any sender         RFPs, replies, and other mail
```

### 8.3 Adapter

`ai_workflows/integrations/email/`:

- `config.py`: the only provider-specific code (presets, domain table, constants); `mail_server(address)`.
- `client.py`: `SmtpSender`, SSL or STARTTLS, retries with backoff.
- `reader.py`: `ImapReader`, reads the whole INBOX (and optionally spam) with `BODY.PEEK`, keeps full text, headers and attachments.
- `inbox.py`: stores each email once, triages, links, starts or resumes a run. Manual triage and **Reprocess** use the same path.
- `outbox.py`: every outgoing email; adds the reference to subject, header and footer. Refuses to send when the attachments together exceed `MAX_EMAIL_ATTACHMENTS_MB`.
- `templates.py`: outgoing emails are HTML with a plain-text alternative. Lanes go in a table (pricing request and follow-up: one row per lane with a blank price column; quote: route, transit, services included / not available, price, lane total, a total row, and declined lanes with the reason). The quote's lane table is built from the stored facts; Claude writes the text around it (`[LANE TABLE]` marks where it goes). At Checkpoint 2 and the shipper-email checkpoints the reviewer edits the whole email, table included, in a rich editor that shows it as it will be sent. The backend cleans the HTML (`nh3`: no scripts, styles, images or event handlers) before storing or sending, and adds the inline styles mail clients need. A quick lane check in the editor (and the full fact check on approval, kept in the audit trail) warns when the edited text no longer states a lane's reference or price. Sent emails show rendered, in a sandboxed frame, in the RFP's email list.
- File names from uploads and email attachments are cleaned once (`tools/imports/filenames.py`: no folders, control or bidi characters, at most 200 characters) and are never written to the log.
- Emailed RFPs: Claude reads the whole email in one `lane_extraction` call (v4), the body and every attachment as text (`documents.read_email`: spreadsheets row by row, PDF page text plus its tables as rows, Word paragraphs plus tables; unreadable files named; a long email cut off with a visible mark). No table is imported by code for an email. Uploaded files only: lanes outside the table: when an uploaded lane table comes with notes, Claude reads the notes once for lanes (`lane_extraction`, in `ingest`). Lanes whose airport pair isn't in the table are merged in, and the RFP waits at the lane review (`column_mapping_review`), with each lane marked *table* or *from text*, until a person confirms them all. When the text names no extra lanes, the table is used as is. If Claude fails, the review still opens with the table lanes and the reason. A text lane is never dropped silently.
- Size limits: an upload over `MAX_FILE_MB` (default 25) is refused (HTTP 413). An inbound email with an attachment over the limit is stored but held in the inbox as `needs_review` (`attachment_too_large`), with nothing read or sent to Claude; once a person labels it (e.g. RFP) it is processed as usual, attachment included.
- The poller runs every `EMAIL_POLL_SECONDS` in a backend thread.
- Sending needs the app mailbox: without it, a run pauses with an error at its first send (no dev outbox), and the UI warns before approving a sending checkpoint.

Both classes sit behind `EmailSender` / `EmailReader` protocols, so an HTTP-API provider can be added without touching nodes.

### 8.4 Inbox triage

1. **Reference match:** codes in the subject, `X-RFP-Ref` header or footer, accepted only from the expected sender (D10); otherwise `needs_review` (`reference_sender_mismatch`).
2. **Threading:** `In-Reply-To` / `References` to a message we sent, from the expected sender.
3. **Shipper with one open proposal:** a reply from an approved shipper address with exactly one open proposal is linked to it (its decision still needs the reference, §8.6).
4. **Shape rules:** a lane-table attachment or RFP-like subject → `rfp_candidate`; a blocked sender → `other`.
5. **LLM** (`EmailTriage`) for the rest; below the threshold → `needs_review` (`low_confidence`).

Triage never replies. `other` mail is only shown.

### 8.5 Matching replies

- Every outgoing email carries the reference in the subject (e.g. `[RFP-7Q2K-L03]`), an `X-RFP-Ref` header, and a footer telling the reader to reply to the same email or keep the reference in a new subject.
- Matching order: reference, then `In-Reply-To`, then subject; each must pass the sender check.
- References to two different RFPs or proposals → `needs_review`. Each inbound Message-ID is stored once.
- A pricing reply with no reference and no thread is never accepted automatically. One that names only the RFP is matched to lanes by airports.

### 8.6 Shipper decisions

The quote asks the shipper to reply keeping the proposal reference, with **accept** or **reject** and an optional **reason**. `classify_shipper_reply` extracts intent, reference and reason with evidence; the reference must also be found in the text by code.

- **Reference missing or intent unclear:** a clarification email is drafted and waits for approval.
- **Unknown reference:** `needs_review`.
- **Accept:** proposal accepted, kickoff runs; reason stored if given.
- **Reject:** proposal rejected; reason or null. A missing reason never triggers a clarification.
- **Question:** an answer is drafted and waits for approval.

### 8.7 Waiting time

For each proposal the UI shows when the quote was sent, our last message, the shipper's last reply (or "no reply yet"), and calendar days waiting since our last message. Display only; no reminders.

### 8.8 Simulator

`scripts/simulator/` plays the other parties. Scenarios are text files in `scenarios/{pricing,shipper,other,suites}/`: header lines, `---`, then the body; reference codes and prices are filled in from the running app.

- **Email transport** (pricing only, when `PRICING_EMAIL_PASSWORD` is set): sent from the pricing mailbox and read by the poller.
- **Inject transport** (`POST /dev/inject-email`): processed exactly like polled mail. Used for shippers and other senders, and for SPF/DMARC failures.

Scenarios cover: priced replies with and without references, missing lanes, unusual units, spreadsheets with odd headers; shipper accept, reject with and without reason, question, missing reference, conditional accept; new RFPs (all feasible, none feasible, hedged requirements, unclear airports, unknown sender, colleague address); marketing, SPF failure; and several RFPs at once. The key case: a marketing sender quoting a real proposal reference must not be linked (D10).

### 8.9 Mail provider

- **No provider setting:** each account's servers come from its address domain. Presets in `config.py`: Yahoo (default), Gmail, AOL, iCloud, Zoho, Fastmail; regional domains such as `yahoo.co.uk` match too. The two accounts may use different providers.
- **Overrides:** `EMAIL_SMTP_*`, `EMAIL_IMAP_*`, `EMAIL_SPAM_FOLDER` win over presets and are required for an unknown domain.
- **Spam folder:** found from the `\Junk` flag, then common names; mail found there is marked spam.
- **Switching** = new addresses and app passwords in `.env`, restart, run the round-trip check.
- A bad configuration is reported at startup ("email poller disabled" with the reason), never silently.
- **Free accounts:** no firm sending limits and new accounts may land in spam; the round-trip check reads the spam folder and warns.

### 8.10 Shipper discovery

1. **Exact address match:** linked, no review.
2. **Known domain, new address:** a suggestion a person confirms with one click.
3. **No match:** a `pending_review` shipper and the `shipper_review` checkpoint, with a prefilled form (name from the signature via LLM, address, domain, lanes, spam and authentication signals). Approve, link, or block.

Nothing is sent to a shipper that isn't `active`; later mail from a blocked address is `other`.

### 8.11 Sender verification and spam signals

SPF, DKIM and DMARC results (from `Authentication-Results`) and the provider's spam verdict are shown as warnings on the review form; they never reject mail on their own. The LLM never decides whether a sender is legitimate.

### 8.12 Inbox review and manual triage

The Inbox page lists every email by tab (All, Needs review, RFP, Pricing, Shipper, Other) with its full text, headers, attachments, authentication signals, label, confidence, threshold, reasoning and highlighted evidence.

- **Attachments:** all downloadable; CSV/Excel preview as a table (first 50 rows, sheet tabs); PDFs, images and text open in a tab; everything is served with `nosniff`.
- **Actions:** label an email by hand (recorded with the reviewer's name) and pick the lane or proposal it belongs to; **Reprocess** a misread reply, with guards that explain when it isn't allowed.

## 9. Data model

SQLModel tables in `models/db/`.

| Table | Holds |
|---|---|
| `user_setting` | Route priority, max legs, auto mode; who changed them and when |
| `import_job` | One per file: source, hash, sheet, mapping and how each column was mapped, threshold, status |
| `email_message`, `email_attachment` | Every email in and out (full content, headers, auth results) and its files |
| `email_triage` | Every triage decision: label, method (rules, LLM, human), confidence, threshold, reasoning, evidence |
| `review_item` | Items waiting for a person, with the reason (`low_confidence`, `no_reference`, `reference_sender_mismatch`, …) |
| `reference` | Every RFP, lane and proposal code with its expected sender |
| `shipper`, `shipper_address` | Shippers (`pending_review`, `active`, `blocked`) and their addresses |
| `rfp`, `lane` | RFPs and lanes: airports, tons, max days, raw and parsed requirements, how they were read, status, decline reason |
| `flight` | Rows of uploaded transit tables; `active` = the upload is valid |
| `route` | Every candidate route per lane: legs, days, services met and unmet, selected, rule and setting |
| `pricing_request`, `pricing_response` | One request row per lane; every price received (latest current), with unclear flag and reason |
| `proposal`, `proposal_lane` | The quote and what was quoted per lane (route, price per ton, total = price × tons, or decline reason); sent, reply and decision times |
| `kickoff_meeting` | Time, attendees, `.ics` |
| `checkpoint` | Each human checkpoint: what was shown, the decision, who, when, whether applied |
| `agent_step` | The audit trail behind the orchestration panel: source, reasoning, evidence, confidence, model, trace ID |
| LangGraph checkpoint tables | Paused runs |

## 10. Actors

### 10.1 Shipper (external, any sender)
Sends an RFP (table and/or text), receives a quote, replies accept or reject with an optional reason, may ask questions or send unrelated mail.

### 10.2 RFP Response Team (the users)
Approves new senders; confirms unsure mappings, lanes from text and requirements; labels unclear emails; decides infeasible lanes; approves the route plan (CP1) and the quote (CP2); enters or chases missing prices; approves clarifications, answers and the kickoff invite; manages settings and transit tables; watches waiting time.

### 10.3 Pricing team (external, one address)
Receives one request per RFP (lane table and CSV) and replies with a price per ton per lane, as text or a spreadsheet, possibly in several emails. Mocked by the simulator and the **Simulate pricing reply** button.

### 10.4 Agents
Column mapper, inbox triage, reference matcher, shipper matcher, requirement parser, route planner, pricing coordinator and reply parser, quote drafter (with fact check), shipper-reply classifier, clarification and answer drafters, kickoff and persistence. Each is a node in §7.4; methods per D1.

### 10.5 Backend
Starts one run per RFP, resumes only after a recorded decision, stores every decision and setting, and serves the UI over REST and WebSocket.

## 11. End-to-end flow

```mermaid
flowchart TD
    A["Email arrives"] --> T["Triage: reference, thread, rules, then LLM"]
    T -- "Unsure or mismatch" --> NR["Human: Inbox review"]
    NR --> R
    T -- "Other" --> OT["Shown only"]
    T -- "RFP" --> R["Import; map columns; RFP reference"]
    T -- "Pricing reply" --> PR["Match lanes; resume"]
    T -- "Shipper reply" --> SR2["Match proposal; resume"]
    R --> SM{"Approved shipper?"}
    SM -- "No" --> SRV["Human: approve, link or block"]
    SRV --> C
    SM -- "Yes" --> C["Requirements: LLM + keyword check"]
    C --> E["Routing engine"]
    E --> F{"Any lane infeasible?"}
    F -- "Yes" --> H2["Human: decline or accept a near miss"]
    H2 --> G
    F -- "No" --> G["CHECKPOINT 1: route plan"]
    G --> I["Pricing request email"]
    I --> PR
    PR --> L{"Every lane priced?"}
    L -- "No" --> N["Follow-up, or human enters prices"]
    N --> PR
    L -- "Yes" --> O["LLM drafts quote; fact check"]
    O --> P["CHECKPOINT 2: approve quote"]
    P --> Q["Quote emailed"]
    Q --> SR2
    SR2 --> V{"Intent?"}
    V -- "Unclear / no reference" --> CL["Human approves clarification"]
    CL --> SR2
    V -- "Question" --> ANS["Human approves answer"]
    ANS --> SR2
    V -- "Reject" --> REJ["Rejection stored"]
    V -- "Accept" --> W["Proposal + kickoff saved (SQL)"]
    W --> KA["Human approves kickoff; .ics sent"]
```

## 12. Human checkpoints

| Checkpoint | When | Actions | Blocks |
|---|---|---|---|
| Inbox review | Triage unsure, or a reference from the wrong sender | Label; link to a lane or proposal | That email |
| Column mapping / lanes from text | Unsure mapping, or an RFP with no table | Confirm, correct, or reject | Using the file |
| New shipper review | Sender matches no approved shipper | Approve, link, block | The whole RFP |
| Requirement confirmation | LLM unsure, ambiguous, or disagrees with keywords | Confirm or edit services | Routing that lane |
| Transit table required | No valid transit table | Upload or re-validate one | Routing every waiting RFP |
| Lane override | No feasible route | Decline, or accept a near miss | Pricing that lane |
| **CHECKPOINT 1: route plan** | Lanes routed or declined | Approve, switch route, decline, re-plan, close | Pricing request |
| Pricing review | Reviewer opens it, or follow-ups run out | Enter price per ton (> 0), or decline | The quote |
| **CHECKPOINT 2: quote** | Quote drafted | Approve, edit, reject; warned if text and lane facts differ | Sending the quote |
| Clarification approval | Reply lacks a reference or a clear decision | Approve, edit, skip | Sending it |
| Shipper question | Reply is a question | Edit and send the drafted answer, or skip | Sending it |
| Kickoff approval | Proposal accepted and stored | Send, change time, or skip; reschedule later | The invite |

Each pending checkpoint is an amber **Needs you** card with its own form on the RFP page; the navigation and status bar count everything waiting on a person.

### 12.1 Auto mode

Off by default (Settings). It skips two reviews, only when there is no doubt; each skip is logged with the reason it would have needed a person.

| Review | Skipped when |
|---|---|
| Requirement confirmation | Claude's confidence ≥ threshold; every service found (Claude's required and possible, plus keyword hits) is used |
| Checkpoint 1 | Every lane has a route meeting all its services and its max days |

Lanes Claude reads from a shipper's email are used without a person whenever Claude's confidence ≥ threshold and every lane is complete and valid, with or without auto mode (user decision).

Always a person, even in auto mode: new senders, unclear emails and mappings, infeasible lanes, missing or unclear prices, and every email to the shipper.

## 13. Agent Orchestration panel

The panel shows reviewers what the agents are doing, from `agent_step`, live over WebSocket.

- **Timeline:** time, agent or human, node, action, status (running, waiting for a person, done, error).
- **Source and reasoning:** the email, text span, file cell, table row or human decision used; reasoning, evidence, confidence against threshold; model and parameters for LLM steps.
- **Filters:** one RFP, one lane, the inbox, or everything; the full Orchestration page adds node and status filters.
- **Trace link:** to Langfuse, or the trace ID to search in the local log.
- **Docked** on the right of every page; collapses to a bottom bar with the latest step and how many threads wait for a person.

### 13.1 RFP workflow progress

Each RFP page opens with a **Workflow progress** card.

- **Pipeline:** nine stages (Intake, Shipper review, Requirements, Route planning, Route approval (CP1), Pricing, Quote & send (CP2), Shipper decision, Kickoff), each with status, a one-line summary (`3/5 lanes priced`) and loop counters.
- **Full flowchart** (toggle, React Flow): every graph node and edge; the path taken solid, untaken branches dashed; each end labelled.
- **Statuses:** pending, running, needs you (amber), waiting for email, done, error (red), stopped, skipped. Blockers are listed as buttons.
- **Decision trail:** decided checkpoints in order, ending in who acts next.
- **Drawer:** a stage's summary, timings, error with **Retry**, checkpoint form, nodes, steps and emails. Intake shows the original email and attachments.
- **Source:** `GET /rfps/{rfp_ref}/progress`, derived by a pure, tested function (`graphs/progress.py`) from stored steps, checkpoints and thread state.

## 14. API surface

Request and response models are in `models/api/`, one module per endpoint. Interactive docs at `/docs`.

| Method | Path | Purpose |
|---|---|---|
| POST, GET | `/imports`, `/imports/{id}` | Upload a file; list imports; status, mapping, errors |
| POST | `/imports/{id}/mapping/decision` | Pick a sheet, confirm or correct mapping or lanes, or reject; resumes waiting RFPs |
| GET | `/inbox`, `/inbox/{id}` | Emails by label; one email with triage and evidence |
| POST | `/inbox/{id}/triage`, `/inbox/{id}/reprocess` | Label by hand and process; read a reply again |
| GET, PUT | `/settings/route-priority` | Route priority, max legs, auto mode |
| GET, POST | `/settings/transit-tables[/{id}]` | List uploads; invalidate or re-validate one |
| POST, GET | `/rfps`, `/rfps/{ref}` | Start a run from an import; list; detail with lanes and attachments |
| GET | `/rfps/{ref}/progress`, `/rfps/{ref}/lanes/{lane_ref}`, `/rfps/{ref}/proposal`, `/rfps/{ref}/emails`, `/rfps/{ref}/steps` | Progress card; lane routes; proposal and waiting time; the RFP's emails; audit trail |
| POST | `/rfps/{ref}/checkpoints/{id}/decision`, `/rfps/{ref}/shipper/decision` | Decide a checkpoint or a new sender; resumes the graph |
| POST | `/rfps/{ref}/actions` | Pricing follow-up, open pricing review, or retry a failed run |
| PUT, GET | `/rfps/{ref}/kickoff`, `/rfps/{ref}/kickoff.ics` | Reschedule; download the invite |
| GET | `/steps`, `/shippers`, `/config`, `/health` | Audit trail; shippers; read-only settings and status |
| GET | `/attachments/{id}[/preview]` | Download, view inline, or preview a table |
| POST | `/dev/inject-email`, `/dev/rfps/{ref}/simulate-pricing-reply` | Dev only: process a simulated inbound email; mock a pricing reply for every open lane |
| WS | `/steps/ws` (also per RFP and inbox) | Live events |

## 15. Error handling

| Failure | Handling |
|---|---|
| LLM error, invalid output, or low confidence | Retried, then sent to a person with the reasoning |
| Unsure column mapping or failing rows | Import waits for a person; bad rows reported with the reason |
| Reference from the wrong sender, or two references | `needs_review`; never linked automatically |
| Pricing reply with no reference or thread | `needs_review` |
| Price missing, unclear, per kg, or ≤ 0 | Kept for the audit trail, marked unclear; lane goes to pricing review. A typed price ≤ 0 is refused (422) |
| Pricing reply missing lanes | Follow-up for those lanes; after the limit, pricing review |
| Shipper reply without reference or clear intent | Clarification drafted for approval |
| Accept or reject without a reason | Stored with a null reason |
| Lane has no feasible route | Infeasible, with reason and near misses, to lane override |
| Quote text doesn't match stored lane facts (price, route, reference, unmet services) | Warning at Checkpoint 2; can still be approved |
| No mailbox when an email must be sent, or send failure | Run pauses with the error; **Retry** after fixing |
| Mail login refused or bad server config | Poller disabled or stopped, with the reason in the status bar |
| Database failure during acceptance | Transaction rolled back; the step fails and can be retried |
| Backend restart mid-run | LangGraph resumes from the last persisted checkpoint |
| WebSocket drop | UI reconnects and reloads |

## 16. Testing

`uv run pytest` runs with SQLite, a fake Claude and a fake mailbox: no network.

- **Routing:** the mock table (including the FAI/ANC island and lanes with no direct flight), every-leg service matching, both priorities, leg limits 1–15, caps, and a brute-force comparison.
- **Transit graph:** additive uploads, newest-file-wins, invalidate and re-validate, rebuild after restart.
- **Imports:** alias and LLM mapping, renamed and reordered headers, sheets, and tables from `.txt`, `.docx` and PDF; text-only RFPs.
- **References and triage:** right and wrong senders, a marketing sender quoting a real reference, two references, threading, the threshold boundary, LLM failure.
- **Graph end to end:** accept, reject without reason, clarification, no transit table, auto mode on and off, prices ≤ 0, reprocessing, requirements from attached files, prices from letters and spreadsheets.
- **Quote fact check, LLM client, tracing** (local log, rotation, fallback), **email adapter and provider presets**, **progress card** logic.
- **API and simulator:** every scenario parses; a simulated RFP runs from inject to acceptance through the API.
- **Frontend:** Vitest unit tests, type check and build in CI.

Manual: `scripts/simulator/roundtrip.py` checks the real mailbox round trip; [data/samples/README.md](data/samples/README.md) is a step-by-step guide with sample files.

**CI** (GitHub Actions, push and PR to `main`): pre-commit on all files, Python tests, frontend checks and build.

## 17. Delivery status

Everything in sections 1–16 is built. Not built (see README, Future scope): OAuth mail providers, database migrations (`reset-db` after schema changes), user accounts and roles, several pricing addresses, airport-code lookup, and multi-process graph reload.

## 18. Risks

| Risk | Mitigation |
|---|---|
| LLM misreads a requirement and the quote promises an unavailable service | Every-leg matching in code; keyword cross-check; two human checkpoints |
| LLM mislabels an email or maps a column wrongly | Threshold, evidence spans, human review |
| A spam email quotes a real reference | Expected-sender rule (D10) |
| Replies drop the reference | Threading fallback, then review or clarification |
| RFPs interleave | One thread per RFP (D4) |
| Mail provider blocks or spam-filters the demo | Round-trip check; inject transport; switch provider in `.env` |
| Anthropic limits or cost | Deterministic steps first; model set in `.env` |
| Audit trail grows large | Raw email stored once; steps hold references and spans |

## 19. Assumptions and open questions

**Decided** = a working choice for this build, changeable. **(open)** = to confirm with the client.

| # | Topic | Assumption | Status |
|---|---|---|---|
| A1 | Pricing request | One email per RFP listing every lane (route and services as context) with its reference. Replies may be partial; the latest price per lane wins. | Decided; (open) per lane vs. per leg pricing |
| A2 | Route length | Max legs is a UI setting: default 2, from 1 to 15. | Decided |
| A3 | Connection time | A leg's transit days include ground handling; connections add no time. Route time = sum of legs. No dates, schedules or capacity. | Decided; (open) |
| A4 | Route priority | Fewest legs, then shortest transit (default); the reverse order in Settings. Ties broken by path text. | Decided |
| A5 | Lowest cost | Listed but disabled: no cost data. | Decided |
| A6 | Partial service | A lane no route fully serves goes to a person, who declines it or accepts a near miss; the quote states unmet services. | Decided; (open) |
| A7 | Shipper decision format | Reply to the quote keeping the proposal reference, with accept or reject. Clarification only when the reference or decision is missing. Acceptance covers the whole proposal. | (open) |
| A8 | Shipper reason | Optional; stored as null if absent. | Decided |
| A9 | Waiting time | Calendar days since our last message; shown only, no reminders. | Decided |
| A10 | Currency and unit | USD per metric ton unless stated; a price must be > 0. Per-kg, ranges or conditions are flagged unclear, never converted. | (open) |
| A11 | Tech stack | React, FastAPI, LangGraph, LlamaIndex + Anthropic, Postgres, Langfuse. | Decided |
| A12 | Python tooling | uv workspace, one lockfile. | Decided |
| A13 | LLM configuration | Model and parameters in `.env`; each call records them. | Decided |
| A14 | Deterministic first | Routing, validation and matching in code; LLM only for language (D1). | Decided |
| A15 | Confidence threshold | `TRIAGE_MIN_CONFIDENCE` = 0.85 for every LLM decision; not editable in the UI. | Decided; tune with real data |
| A16 | Column names | Any names; aliases first, then LLM, then a person. | Decided |
| A17 | Multi-sheet files | The user picks the sheet or table. | Decided |
| A18 | Pricing team | One address (`PRICING_EMAIL`); only its replies are trusted as prices. | Decided |
| A19 | Email accounts | Two free mailboxes (Yahoo by default) with app passwords over SMTP/IMAP. | Decided |
| A20 | Simulated parties | Pricing team, shippers and other senders are played by the simulator; a tester can also email the app as a shipper. | Decided |
| A21 | Shipper identity | By sender address; a person approves each new one; domain matches are only suggestions. | Decided |
| A22 | Inbox scope | General purpose; non-RFP mail is labelled `other` and only shown. | Decided |
| A23 | Reference codes | `RFP-XXXX`, lanes `RFP-XXXX-L01`, proposals `PRP-XXXX`, in every email we send. | Decided |
| A24 | Tracing | Langfuse Cloud, optional; otherwise a rolling local JSON log. | Decided |
| A25 | Route data | Only the uploaded transit table; no live schedules or cost. | Decided |
| A26 | LLM model | `claude-sonnet-5-5`, effort `medium`. | Decided |
| A27 | Transit table source | Uploaded in the UI only, no seeding; uploads add up; newest file wins per airport pair; files can be invalidated. RFPs wait until one exists. | Decided |
| A28 | Kickoff | Default 2 days after acceptance at 10:00 UTC; a time proposed by the shipper wins; sent as an `.ics` invite after approval. No calendar account is booked. | Decided |
| A29 | Pricing follow-up | Sent when a reviewer clicks it, listing missing lanes only; after 2, pricing review opens. | Decided |
| A30 | Outbound without a mailbox | Not supported; inject mode covers inbound only. | Decided |
| A31 | Lane references | Created at ingest; registered for pricing after Checkpoint 1. | Decided |
| A32 | Mail provider | Picked from each address's domain; `.env` overrides for other domains. | Decided |
| A33 | Services | Six fixed services; standard general cargo is on every flight. A service counts only if **every leg** offers it. Unclear wording is never guessed. | Decided |
| A34 | Lanes | Each RFP row is one lane, even if two rows share an airport pair. | Decided |
| A35 | Airport codes | Only checked to be 3 letters, not against an IATA list. A code in no transit table gives "no route" and goes to a person. | Decided |
| A36 | Totals | Lane total = price per ton × tons; tons don't affect routing (no capacity data). | Decided |
| A37 | Users | One team, no login; reviewers type their name, recorded with each decision. | Decided |
| A38 | Auto mode | Off by default; skips only the three reviews in §12.1, and never an email to a shipper. | Decided |

## 20. Change log

**v0.10 (2026-12-06/07):** unstructured inputs and safety checks.
- RFPs and pricing replies as tables in `.txt`, `.docx` and PDF, or as plain text read by Claude (§6.2).
- Auto mode (§12.1). Prices must be > 0 (§15). The quote is checked against stored lane facts, with a warning at CP2 (including a price changed by hand).
- Reprocess a misread email; emails shown per lane. Max legs 1–15, with a faster iterative-deepening search (§7.5).
- Doc pass: assumptions A33–A38, auto mode, testing as built; trimmed.
- Pricing replies are read only by Claude (user decision): the body and every attachment (PDF, Word, text, CSV, Excel; images and scans are named but can't be read) in one call, with every lane of the RFP, including lanes not sent for pricing. Prompt `pricing_reply` v5: per-leg prices and conflicting figures in one reply are flagged unclear. The pricing review can save some lanes and keep waiting for the rest. One email reader for every email (`documents.read_email`: triage, shipper RFPs, pricing replies); Word and PDF tables via the import's `reader.document_tables`. Shipper RFP emails are read only by Claude (body and every attachment, structured or not); a person confirms the lanes only when Claude is unsure (fixes a prose email with a comma being read as a CSV). Prompts `lane_extraction` v5, `pricing_reply` v7. An email body with a table (HTML part) is read from its HTML, one " | " line per row, since mail clients flatten the plain-text copy of a table; quoted earlier mail keeps its "> " marks.

**v0.9 (2026-12-05):** in-memory transit graph with additive uploads, newest-file-wins and invalidate/re-validate (§7.5); attachments on the RFP's Intake stage; reference footer wording; searchable dropdowns.

**v0.8:** name AirQuote and license; workflow progress card and flowchart (§13.1); collapsible panel; Langfuse SDK 5 and `LANGFUSE_BASE_URL`; checkpoint pool health checks.

**v0.7:** Yahoo Mail and provider-neutral email (§8.9); optional Langfuse with local trace log.

**v0.6:** one pricing email per RFP with partial replies and follow-ups (A1); LLM-first requirements with keyword cross-check (D1); max legs setting; new checkpoints (`transit_table_required`, `pricing_review`, `kickoff_approval`); Langfuse Cloud; persistence in `ai_workflows`; simulator in `scripts/`; no dev outbox; pre-commit and CI.
