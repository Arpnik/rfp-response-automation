# Design Doc: RFP Response Automation

**Status:** Draft v0.5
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
- Request prices from the pricing team per lane by email, and parse their replies.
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

- Paid or production email infrastructure. This version uses free Gmail accounts, with the email code behind an interface so a paid provider can be swapped in later.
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
| `LLM_TEMPERATURE` | Sampling temperature. Default `0` for repeatable extraction. |
| `LLM_MAX_TOKENS` | Output token limit per call |
| `LLM_MAX_RETRIES` | Validation retries per call. Default `1`. |
| `TRIAGE_MIN_CONFIDENCE` | Minimum LLM confidence to accept a triage label. Default `0.85`, tuned after testing. |
| `APP_EMAIL`, `APP_EMAIL_PASSWORD` | App inbox |
| `PRICING_EMAIL`, `PRICING_EMAIL_PASSWORD` | Pricing team address |
| `SHIPPER_EMAIL`, `SHIPPER_EMAIL_PASSWORD` | Test shipper account (simulator only) |
| `OTHER_EMAIL`, `OTHER_EMAIL_PASSWORD` | Optional test account for marketing and unknown senders |
| `DATABASE_URL` | PostgreSQL connection string |
| `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Langfuse connection |

The model name and its parameters are in `.env` so they can be changed without a code change. Each LLM call records the model and parameters it used, so a result can be reproduced later.

**Database settings (edited in the UI).** Set by the user, and stored with who changed them and when.

| Setting | Default | Options |
|---|---|---|
| Route priority | Fewest legs, then shortest total transit time | Fewest legs, then shortest total transit time; shortest total transit time, then fewest legs; lowest cost (disabled until cost data is imported) |

## 4. System architecture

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
| Email integration | Python, Gmail SMTP and IMAP | Sends from the app account; reads the whole inbox |
| Simulator | Python script | Sends presaved emails from test accounts: pricing replies, shipper replies, RFPs, marketing and price questions |
| Calendar integration | Logged event plus .ics export | Kickoff meeting creation |
| Observability | Langfuse, self-hosted | Traces for LLM calls, LangGraph nodes, and email actions |
| Database | PostgreSQL (SQLite for quick local tests) via SQLModel | Emails, imports, triage results, references, proposals, decisions, audit trail, LangGraph checkpoints |
| Runtime | Docker Compose | Runs PostgreSQL, Langfuse, and the backend. The backend image is built from the repo root so it can include `models/` and `ai_workflows/`. |

### 4.2 Dependency direction

```
frontend  ──HTTP/WS──▶  backend  ──imports──▶  ai_workflows  ──imports──▶  models
                           │                                                 ▲
                           └──────────────imports────────────────────────────┘
```

- The frontend talks to the backend only over HTTP and WebSocket. It never imports Python code.
- The backend starts and resumes workflows by calling `ai_workflows`. It does not contain agent logic.
- `ai_workflows` contains all LangGraph graphs, LLM calls, file import, triage, matching, routing, email and calendar integrations, and the simulator.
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
| Obvious requirement phrases ("standard general cargo", "no special services") | Deterministic keyword rules first. LLM only for the rest. |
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

The backend exposes one WebSocket channel per RFP, and a separate channel for the inbox. The frontend subscribes on load and receives each `agent_step` and inbox change as it is written. If the connection drops, the frontend reloads history from REST and resubscribes.

## 5. Project structure

```
rfp-response-automation/
├── pyproject.toml                  uv workspace root; members: backend, ai_workflows, models
├── uv.lock                         one lockfile for all Python packages
├── frontend/                       React + TypeScript (Vite)
│   └── src/
│       ├── pages/                  inbox, imports, RFP list, RFP detail, proposal view, settings
│       ├── components/             inbox review form, checkpoint panel, orchestration panel, lane table
│       └── api/                    typed client for the backend
│
├── backend/                        FastAPI
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py                 app factory, startup, background poller
│   │   ├── routes/                 HTTP and WebSocket routers, one file per resource
│   │   ├── services/               use cases: ingest_file, decide_checkpoint, triage_manually, get_steps
│   │   ├── persistence/            database session, repositories
│   │   └── realtime/               WebSocket hub
│   └── tests/
│
├── ai_workflows/                   LangGraph, LlamaIndex, imports, triage, integrations, simulator
│   ├── pyproject.toml
│   ├── graphs/                     rfp_graph.py: the graph definition and its edges
│   ├── nodes/                      one module per node (see section 7.4)
│   ├── llm/                        LlamaIndex Anthropic client, prompt templates, structured calls
│   ├── tools/
│   │   ├── routing/                deterministic routing engine
│   │   ├── shipper_matching/       deterministic sender matching and spam signals
│   │   ├── references/             reference code generation and matching rules
│   │   ├── triage/                 deterministic triage rules, then the LLM triage call
│   │   └── imports/                CSV and Excel reading, alias matching, value validation
│   ├── integrations/
│   │   ├── email/                  Gmail SMTP and IMAP adapter, inbox reader, poller
│   │   └── calendar/               kickoff meeting and .ics export
│   ├── observability/              Langfuse client, callback handler, span helpers
│   ├── simulator/                  email simulator script
│   │   └── scenarios/              presaved email text and sample files, one per scenario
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
├── data/                           transit table and sample RFP (mock data)
├── docs/                           design doc and decision records
├── docker-compose.yml              PostgreSQL, Langfuse, backend, frontend
├── backend/Dockerfile              built with the repo root as context, uses uv
└── README.md
```

**Folder rules**

- Every Pydantic model lives under `models/`. No model classes are declared inside `backend/` or `ai_workflows/`.
- API request and response models live in `models/api/request/` and `models/api/response/`, one module per endpoint.
- LLM output classes live in `models/llm/`, and all of them extend one base class (section 7.2).
- Prompts live in `ai_workflows/llm/` as text templates, not in models.
- Python is managed with uv. One workspace at the root has one lockfile. Each package has its own `pyproject.toml`. Commands run through `uv run`, and the Dockerfile installs with `uv sync`.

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

- **Uploads:** RFP sheets and transit tables uploaded in the UI.
- **Email attachments:** an RFP sent by a shipper, or a pricing reply with a spreadsheet, is processed the same way. The attachment is stored against its email.
- **Our outbound quote:** the quote email is text. It may also include a CSV attachment in our canonical layout, which needs no mapping.

## 7. Agents, workflow, and LLM calls

### 7.1 LangGraph graph

The graph is defined in `ai_workflows/graphs/rfp_graph.py`. Its state is `RfpWorkflowState` in `models/workflow/`, a Pydantic model that holds the RFP reference, shipper ID (empty until reviewed), import job IDs, lane statuses, lane references, selected routes, pricing responses, the current checkpoint, and the Message-IDs of outgoing and incoming emails.

**Nodes and edges**

```
ingest (import file, map columns, validate; RFP reference created)
  → [interrupt: column_mapping_review] if any mapping is low confidence
  → discover_shipper (match sender; [interrupt: shipper_review] if no approved match)
  → parse_requirements (keyword rules, then LLM)
  → [interrupt: requirement_confirmation] if any lane is ambiguous
  → plan_routes (deterministic)
  → [interrupt: lane_override] if any lane is infeasible
  → [interrupt: route_plan_approval]                    CHECKPOINT 1
  → create_lane_references (one per lane)
  → send_pricing_requests (email, lane reference in subject and footer)
  → await_pricing_replies (poller resumes graph by lane reference)
  → parse_pricing_replies (LLM, or deterministic if the reply is a table)
  → check_all_lanes_priced
        ├─ missing lanes → send_pricing_followup → await_pricing_replies
        └─ complete      → create_proposal_reference → draft_quote (LLM)
  → [interrupt: quote_approval]                         CHECKPOINT 2
  → send_quote (email, proposal reference in subject and footer; records sent time)
  → await_shipper_reply (poller resumes graph by proposal reference; UI shows days waiting)
  → classify_shipper_reply (LLM: intent, proposal reference, optional reason)
        ├─ no proposal reference, or intent unclear → [interrupt: clarification_approval] → send_clarification → await_shipper_reply
        ├─ question                                  → [interrupt: answer_shipper] → send_answer → await_shipper_reply
        ├─ reject (reason may be empty)              → record_rejection → END
        └─ accept (reason may be empty)              → kickoff_and_persist → END
```

**Rules for nodes**

- A node reads from state, does one job, and returns an updated state. It writes an `agent_step` row before and after its work.
- A node that calls a model uses LlamaIndex. It never calls an LLM provider's SDK directly.
- A node that sends email goes through the email integration, never directly through SMTP.
- `send_quote` refuses to run unless the RFP's shipper record is `active`. An unapproved sender can never receive a quote, even if the graph is resumed by mistake.
- Interrupts persist state through the LangGraph checkpointer in PostgreSQL. A resumed run continues from the interrupted node.

### 7.2 LLM calls with LlamaIndex

The app calls Anthropic models through LlamaIndex's Anthropic integration. The model name and parameters come from `.env` (section 3).

Every LLM call follows one pattern:

1. Load a prompt template from `ai_workflows/llm/`.
2. Pass it to LlamaIndex with a Pydantic output class from `models/llm/`.
3. Receive a validated object. If validation fails, LlamaIndex retries up to `LLM_MAX_RETRIES` with the error message. If that fails too, the node sends the input to a human.
4. Compare the returned confidence with the threshold. Below the threshold, the result is not used automatically; it goes to the review queue.
5. Record the model, parameters, prompt version, and output in the audit trail and in Langfuse.

**Base decision type.** Every LLM output class extends `LlmDecision`, which has three required fields:

- `confidence`: a number from 0 to 1.
- `reasoning`: a short explanation of why the result was chosen.
- `evidence`: a list of exact spans from the source text, each with the source ID (message or file), the quoted text, and its character or cell position.

Because every output carries its evidence, the audit trail can show which words led to each decision.

**Output classes**

| Output class | Used by | Fields (beyond `LlmDecision`) |
|---|---|---|
| `ColumnMapping` | column mapping for unmatched headers | source header, canonical field (or none), sample values used |
| `EmailTriage` | inbox triage, when deterministic rules don't decide | label (rfp_candidate, pricing_reply, shipper_reply, other) |
| `RequirementExtraction` | parse_requirements | required services (from a fixed enum), ambiguous phrases |
| `PricingReplyExtraction` | parse_pricing_replies | list of (lane reference, price per ton, currency, unclear flag) |
| `QuoteDraft` | draft_quote | subject, body, per-lane summary |
| `ShipperReplyClassification` | classify_shipper_reply | intent (accept, reject, question, other); proposal reference (nullable); reason (nullable) |
| `ContactExtraction` | discover_shipper | sender name from the From header or signature (nullable) |

The fixed services enum is: `FRAGILE_HANDLING`, `DANGEROUS_GOODS`, `HIGH_VALUE_SECURITY`, `OVERSIZED_CARGO`, `TEMPERATURE_CONTROLLED_2_8C`, `STANDARD_GENERAL_CARGO`.

### 7.3 Observability with Langfuse

- Every RFP run is one Langfuse trace, with `session_id` set to the RFP reference so all runs for one RFP group together.
- Each LangGraph node is a span. Each LlamaIndex call is a generation, with model, prompt version, output, confidence, token counts, and latency.
- Each email send, each poll, each file import, and each triage decision is a span, with the Message-ID, file name, and reference codes as metadata.
- The routing engine's output for each lane is attached to the lane's span, so a developer can see why a route was chosen.
- Langfuse runs in Docker Compose next to the backend. Its URL is set through an environment variable.

Langfuse is for developers and cost tracking. The Agent Orchestration panel is for reviewers, and reads from `agent_step`.

### 7.4 Nodes

| Node module | Type | Input | Output |
|---|---|---|---|
| `ingest.py` | Deterministic, with file import and column mapping | Uploaded file or inbound email attachment | RFP reference, lanes, sender address, raw text, import job |
| `triage_email.py` | Deterministic rules, then LLM (`EmailTriage`) | Any inbound email | Label, confidence, threshold, reasoning, evidence |
| `discover_shipper.py` | Deterministic (shipper matching), plus `ContactExtraction` | Sender address, sender domain, From header | Matched shipper, or a pending shipper and a review interrupt |
| `parse_requirements.py` | Deterministic keyword rules, then LLM | Raw requirement text per lane | `RequirementExtraction` per lane |
| `plan_routes.py` | Deterministic (routing engine) | Lane, transit table, required services, route priority setting | Candidate routes and selected route per lane |
| `create_lane_references.py` | Deterministic | Approved routes | One lane reference per lane |
| `send_pricing_requests.py` | Email | Approved routes and lane references | Pricing request emails, with Message-IDs stored |
| `await_pricing_replies.py` | Poller | Pending lane references and Message-IDs | Matched replies, which resume the graph |
| `parse_pricing_replies.py` | Deterministic if the reply is a table, otherwise LLM | Reply text or attachment | `PricingReplyExtraction` per reply |
| `create_proposal_reference.py` | Deterministic | Priced lanes | Proposal reference |
| `draft_quote.py` | LLM | Priced lanes, routes, and proposal reference | `QuoteDraft` |
| `send_quote.py` | Email | Approved quote | Sent Message-ID and sent time |
| `classify_shipper_reply.py` | LLM | Shipper reply | `ShipperReplyClassification` |
| `request_clarification.py` | Email (after approval) | Missing reference or unclear intent | Clarification email and sent time |
| `kickoff_and_persist.py` | Deterministic | Accepted proposal | Kickoff meeting record, proposal rows in one transaction |

### 7.5 Routing engine

The routing engine lives in `ai_workflows/tools/routing/`. It has no LLM dependency and no I/O of its own. Its inputs are the transit table, a lane, and the route priority setting. Its outputs are candidate routes and the selected route.

**Route search.** The engine builds a graph of airports from the transit table and enumerates every route with at most two legs that serves the lane. A route is kept only if every requested service is available on every leg, and its total transit time is within the lane's maximum.

**Route priority.** The selected route is chosen by the user's setting:

- Fewest legs, then shortest total transit time (default).
- Shortest total transit time, then fewest legs.
- Lowest cost. Disabled until cost data is imported.

**Transit time.** Each leg's transit days from the table are summed to give a route's total. Connection time is not modeled (assumption A3).

Each selected route records the rule and the setting that produced it, so it can be traced like any other step.

## 8. Email integration

### 8.1 Accounts

| Account | Role | Who operates it | Credentials |
|---|---|---|---|
| App | The client's inbox. The app sends from here and reads everything that arrives. | The app | `APP_EMAIL`, `APP_EMAIL_PASSWORD` |
| Pricing | The pricing team. One address (A12). | Simulator script in testing | `PRICING_EMAIL`, `PRICING_EMAIL_PASSWORD` |
| Shipper (test only) | A stand-in for a real shipper, used for RFPs, accept, reject, and questions. | Simulator script | `SHIPPER_EMAIL`, `SHIPPER_EMAIL_PASSWORD` |
| Other senders (test only, optional) | Marketing emails, price questions, and unknown senders. | Simulator script | `OTHER_EMAIL`, `OTHER_EMAIL_PASSWORD` |

Every account uses a Gmail app password, which requires 2-Step Verification on that account. Credentials live in the `.env` file. The app's production code reads only the app account's credentials.

### 8.2 Message flow

```
App ──SMTP──▶ Pricing            pricing request, one per lane, with lane reference
App ◀──IMAP── Pricing            price reply, must carry the lane reference
App ──SMTP──▶ Approved shipper   quote, with proposal reference and an accept or reject request
App ◀──IMAP── Any sender         RFPs, shipper replies, pricing replies, and other mail
```

### 8.3 Adapter

`ai_workflows/integrations/email/` contains:

- `client.py`: `send(to, subject, body, attachments, in_reply_to, reference_headers) -> message_id`, over SMTP (`smtp.gmail.com`, port 587, STARTTLS).
- `reader.py`: `fetch_new() -> list[InboundEmail]`, over IMAP (`imap.gmail.com`, port 993), reading the whole INBOX from any sender. It stores the full text, raw headers, and attachments.
- `poller.py`: runs every 30 seconds in the backend's background task. It sends each new email to triage, then to reference matching, and resumes any graph run that a matched reply belongs to.

Both `client.py` and `reader.py` work with any Gmail account. The simulator uses the same code with its test credentials, so the send and read paths are tested identically.

### 8.4 Inbox triage

Every inbound email goes through triage, in this order:

1. **Reference match (deterministic).** Look for reference codes in the subject, the `X-RFP-Ref` header, and the body footer. A match counts only if the sender is the address expected for that reference (D10). A pricing reply with a lane reference from the pricing address is labeled `pricing_reply`. A decision with a proposal reference from that shipper's approved address is labeled `shipper_reply`. A reference from any other sender is labeled `needs_review`, with reason `reference_sender_mismatch`.
2. **Threading match (deterministic).** If there is no reference, match `In-Reply-To` or `References` to a message we sent. A match from the expected sender is labeled as above. Otherwise continue.
3. **Sender and shape rules (deterministic).** A message with a lane table attachment from any sender, or an RFP-like subject or body, is an `rfp_candidate`. Mail from a blocked sender is `other`, and is logged only.
4. **LLM triage (`EmailTriage`).** Everything left is classified by the LLM with confidence and reasoning. If confidence is at or above `TRIAGE_MIN_CONFIDENCE`, the label is used. Otherwise the email goes to `needs_review` with reason `low_confidence`.

Triage never sends a reply. An email labeled `other` is shown in the inbox, and a human decides what to do with it.

### 8.5 Matching replies to lanes and proposals

1. Each outgoing email carries three markers: a reference in the subject (such as `[RFP-7Q2K-L03]`), an `X-RFP-Ref` header, and a footer line that repeats the reference.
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

`ai_workflows/simulator/` is a standalone script that sends presaved emails from its test accounts. Each scenario is a text file in `scenarios/`, with its sender, subject, body, and any sample file, and the reference codes filled in from the running app's data.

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
| New RFP from an unknown sender | Other | Shipper discovery and review |
| New RFP as a spreadsheet with unusual headers | Shipper | Column mapping and mapping review |
| RFP that fails SPF | Other | Warning on review form |
| Marketing email | Other | `other`, shown to a human |
| Price question about the app's quote, from a marketing address that quotes a proposal reference | Other | Sender mismatch (D10), `needs_review` |
| Several RFPs at once | Shipper and Other | Threads stay separate |

The price-question scenario matters most. A marketing sender that quotes a proposal reference must not be linked to that proposal, because the reference alone doesn't prove the sender is the shipper. The email goes to a human.

### 8.9 Gmail constraints

- Gmail's free sending limit is not confirmed for personal accounts. The Google Workspace limit is 2,000 messages per day per user, and the demo sends a few hundred messages at most.
- New accounts sometimes send to spam. The first round-trip test checks the spam folder.
- Google may change limits or sign-in rules without notice. The email adapter keeps all Gmail-specific settings in one config file.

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

- SPF, DKIM, and DMARC results come from the `Authentication-Results` header that Gmail adds. A failed or missing result is shown as a warning on the review form. It does not reject mail automatically.
- Gmail's spam verdict, if present, is shown the same way.
- The LLM never decides whether a sender is legitimate. Matching and signals are deterministic, and the human makes the decision.
- Replies go only to approved shipper addresses. Nothing is sent to the sender of a blocked message.

### 8.12 Inbox review and manual triage

Any email that triage can't label with confidence, and any email a human wants to look at, appears in the **Inbox** page of the UI.

- **Tabs:** RFP, Pricing, Shipper, Other, Needs review.
- **Each email shows:** the full text, headers, attachments, sender, authentication signals, the agent's label, confidence, the threshold used, reasoning, and the evidence spans highlighted in the text.
- **Actions:** mark the email as an RFP, a pricing reply, a shipper reply, or other. The human's choice is recorded with the reviewer's name. Processing then runs the matching node, with `actor = human` in its audit row.
- **Reference help:** if a human marks an email as a pricing or shipper reply, the UI asks which lane or proposal it belongs to, from a list of open references, and records that link.

The threshold is set in `.env` and shown read-only in the UI.

## 9. Data model

Tables are SQLModel classes in `models/db/`. Domain objects are plain Pydantic models in `models/domain/`.

| Entity | Key fields | Notes |
|---|---|---|
| `user_setting` | key, value, changed_by, changed_at | UI-editable settings, such as route priority. Each change is kept. |
| `import_job` | id, source (upload, email_attachment, transit_table), source_ref, file_name, file_hash, sheet_name, mapping, mapping_methods, mapping_confidence, threshold_used, status, created_at | One per file import. Keeps how each column was mapped. |
| `email_message` | id, message_id (unique), in_reply_to, references, from_address, to_address, subject, body_text, raw_headers, raw_source_path, received_at, sent_at, direction, spf, dkim, dmarc, spam_verdict | Every inbound and outbound email. Keeps the full content so any decision can be re-checked. |
| `email_attachment` | id, email_message_id, file_name, file_hash, stored_path, import_job_id (nullable) | Attachments, linked to any import they produced |
| `email_triage` | id, email_message_id, label, method (deterministic, llm, human), confidence, threshold_used, reasoning, evidence, decided_by, is_current, created_at | One row per triage decision. `threshold_used` is the value from `.env` at the time. |
| `review_item` | id, email_message_id (nullable), import_job_id (nullable), reason, status, resolved_label, resolved_by, resolved_at | Reasons: low_confidence, no_reference, reference_sender_mismatch, multiple_references, unknown_sender, clarification_needed, mapping_unclear |
| `reference` | ref (unique), kind (rfp, lane, proposal), rfp_id, lane_id, proposal_id, expected_sender, created_at | Every reference code and the sender address it must come from |
| `shipper` | id, name, status, approved_by, approved_at, created_at | Status: pending_review, active, blocked |
| `shipper_address` | id, shipper_id, email (unique), match_source | match_source: approved, linked, suggested. Only approved addresses receive email. |
| `rfp` | id, rfp_ref (unique), shipper_id (nullable until reviewed), sender_address, subject, import_job_id, received_at, status | Status includes pending_review |
| `lane` | id, rfp_id, lane_ref (unique), import_job_id, origin, destination, tons, max_transit_days, raw_requirements_text, parsed_requirements, status | Status: parsed, infeasible, routed, priced, quoted, accepted, rejected |
| `flight` | id, import_job_id, origin, destination, transit_days, services (set) | Loaded from the transit table |
| `route` | id, lane_id, total_transit_days, legs (ordered), services_met, services_unmet, selected, rule_applied, priority_setting | Candidate routes; one is selected per lane |
| `pricing_request` | id, lane_id, sent_at, message_id, body, status | One per lane |
| `pricing_response` | id, pricing_request_id, email_message_id, price_per_ton, currency, raw_text, confidence | Parsed from the reply |
| `proposal` | id, rfp_id, proposal_ref (unique), status, sent_at, last_sent_at, last_reply_at, message_id, decided_at, decision, reason (nullable), decision_email_id | Status: draft, pending_approval, sent, accepted, rejected. `last_sent_at` drives the waiting time in the UI. |
| `proposal_lane` | proposal_id, lane_id, route_id, price_per_ton, total_price | Snapshot of what was quoted |
| `kickoff_meeting` | id, proposal_id, scheduled_for, attendees, ics_ref | Created on acceptance |
| `checkpoint` | id, rfp_id, type, status, decided_by, decided_at, notes | Human approvals and their outcomes |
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
8. Sets the route priority in the settings page.
9. Answers any shipper questions the agent passes on.
10. Watches the waiting time on each proposal and decides whether to chase.
11. Monitors kickoff status.

### 10.3 Pricing Team (external, one address)

1. Receives one pricing request email per lane, each with its lane reference.
2. Replies with a price per ton for that lane, keeping the lane reference in the subject. The reply may be text or a spreadsheet. The simulator includes replies with missing references, missing lanes, odd column names, or unusual wording.

### 10.4 Agents (system)

**Column mapper (deterministic, then LLM).** Maps the headers of any imported file to our fields, using the order in section 6.2.

**Inbox triage (deterministic, then LLM).** Labels every inbound email, using the order in section 8.4. Each label comes with its method, confidence, threshold, reasoning, and evidence.

**Reference matcher (deterministic).** Links a reply to its RFP, lane, or proposal using reference codes and the expected-sender rule (D10). Mismatches go to review.

**Requirement parser (deterministic rules, then LLM).** Applies keyword rules to requirement text first. The LLM handles what the rules don't cover, and returns a `RequirementExtraction`. Ambiguous output goes to the requirement confirmation checkpoint, and is not guessed.

**Shipper matcher (deterministic).** Matches the RFP's sender to a shipper record, using the rules in section 8.10. An unknown sender creates a pending shipper and pauses the run for review. No LLM is involved.

**Route planner (deterministic).** Finds all candidate routes within the limits, marks each with its unmet services, and selects one by the route priority setting. A lane with no feasible route is marked infeasible and goes to the override checkpoint.

**Pricing coordinator (email).** Creates a lane reference for each lane after Checkpoint 1 approval, then sends one pricing request per lane. Lanes with no reply are followed up.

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
    D -- "No" --> E["Routing engine: plan routes"]
    E --> F{"Any lane infeasible?"}
    F -- "Yes" --> H2["Human: decline or override lane"]
    H2 --> G
    F -- "No" --> G["CHECKPOINT 1: approve route plan"]
    G --> I["Email: pricing request per lane, with lane reference"]
    I --> PR
    PR --> K["Parse pricing reply: table or LLM"]
    K --> L{"Every lane priced?"}
    L -- "No" --> N["Follow-up email"]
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
```

## 12. Human checkpoints

| Checkpoint | When | Reviewer sees | Actions available | Blocks |
|---|---|---|---|---|
| Inbox review | Triage is low confidence, or a reference came from the wrong sender | Full email, headers, attachments, label, confidence, threshold, reasoning, evidence | Label as RFP, pricing reply, shipper reply, or other; pick the lane or proposal it belongs to | Processing of that email |
| Column mapping review | An import's headers aren't mapped with confidence | Original headers, sample values, proposed mapping with reasoning | Confirm, correct any column, or reject the file | Using that file's rows |
| New shipper review | Sender matches no approved shipper | Prefilled form: name, address, domain, parsed lanes, spam and authentication signals | Approve as new shipper, link to an existing shipper, or block the sender | Everything for that RFP, including any email |
| Requirement confirmation | Requirement parser is ambiguous | Raw text, proposed services, ambiguous phrases | Confirm, edit services | Route planning for that lane |
| Lane override | Lane is infeasible | Reason, nearest partial routes | Decline lane, or accept a partial route | Pricing for that lane |
| CHECKPOINT 1: Route plan | All lanes routed or declined | Selected route per lane, unmet services, priority setting used | Approve, edit a route, decline a lane | Pricing requests |
| CHECKPOINT 2: Quote | Quote drafted | Full quote email and prices | Approve, edit text or price, reject | Sending to shipper |
| Clarification approval | Shipper's reply has no proposal reference, or an unclear decision | Shipper's reply, the drafted clarification | Approve, edit, or skip | Sending the clarification |
| Shipper question | Reply classified as question | Shipper's question | Answer (drafted by agent, edited by human) | Acceptance |

## 13. Agent Orchestration panel

The panel is the main way reviewers see what the system is doing.

- **Timeline:** one row per step, showing time, agent or human, node, action, and status (running, waiting for human, done, error).
- **Source and reasoning:** each row shows the source it used (a specific email, a span of its text, a file and column, a table row, or a human decision), the reasoning, the evidence, and the confidence against the threshold. LLM rows also show the model and parameters used.
- **Waiting indicators:** a clear marker wherever the graph is paused at a checkpoint or waiting for a reply.
- **Per-RFP and per-lane filters:** show the steps for one RFP, or one lane within it.
- **Developer link:** each step links to its Langfuse trace, for developers only.

Steps come from the `agent_step` table and are pushed over WebSocket.

## 14. API surface

Request and response models are in `models/api/request/` and `models/api/response/`, one module per endpoint.

| Method | Path | Request model | Response model | Purpose |
|---|---|---|---|---|
| POST | `/imports` | `ImportFileRequest` | `ImportJobResponse` | Upload a CSV or Excel file and start mapping |
| GET | `/imports/{import_id}` | none | `ImportJobResponse` | Import status, mapping, and validation errors |
| POST | `/imports/{import_id}/mapping/decision` | `MappingDecisionRequest` | `ImportJobResponse` | Confirm or correct column mapping |
| GET | `/inbox` | none (filters as query params) | `InboxListResponse` | Emails by label and status |
| GET | `/inbox/{message_id}` | none | `InboxItemResponse` | One email with its triage, attachments, evidence, and threshold |
| POST | `/inbox/{message_id}/triage` | `ManualTriageRequest` | `ManualTriageResponse` | Human labels an email, links it to a reference, and processes it |
| GET | `/settings/route-priority` | none | `RoutePrioritySettingResponse` | Current route priority and available options |
| PUT | `/settings/route-priority` | `RoutePrioritySettingRequest` | `RoutePrioritySettingResponse` | Change route priority |
| POST | `/rfps` | `IngestRfpRequest` | `RfpResponse` | Start an RFP run from an import |
| GET | `/rfps` | none | `RfpListResponse` | RFPs in progress, by status |
| GET | `/rfps/{rfp_ref}` | none | `RfpDetailResponse` | RFP with lanes, references, and status |
| GET | `/rfps/{rfp_ref}/lanes/{lane_ref}` | none | `LaneDetailResponse` | Lane detail with candidate routes |
| POST | `/rfps/{rfp_ref}/checkpoints/{checkpoint_id}/decision` | `CheckpointDecisionRequest` | `CheckpointResponse` | Approve, edit, or reject; resumes the graph |
| GET | `/rfps/{rfp_ref}/proposal` | none | `ProposalResponse` | Proposal with sent time, last reply time, days waiting, and decision |
| POST | `/rfps/{rfp_ref}/shipper/decision` | `ShipperDecisionRequest` | `ShipperDecisionResponse` | Approve as new shipper, link to an existing one, or block; resumes the graph |
| GET | `/rfps/{rfp_ref}/steps` | none | `AgentStepListResponse` | Audit trail for one RFP |
| GET | `/shippers` | none | `ShipperListResponse` | Known shippers, their status, and their addresses |
| WS | `/rfps/{rfp_ref}/ws` | none | `AgentStep` stream | Live steps for one RFP |
| WS | `/inbox/ws` | none | `InboxChange` stream | Live inbox changes |

The simulator is not part of the API. It talks to the email accounts directly.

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
| Pricing reply missing a lane | Follow-up email; after a set number of attempts, flagged for a human |
| Pricing reply has an unclear price or unit | Flagged for a human; not guessed |
| Lane has no feasible route | Marked infeasible; sent to the override checkpoint |
| Email send fails | Node retries with backoff; after repeated failure, the run pauses and the reviewer is alerted |
| Gmail rejects a login or hits a limit | Poller stops, the audit trail records the error, and the reviewer is alerted |
| Anthropic API error or rate limit | Node retries with backoff; after repeated failure, the run pauses and the reviewer is alerted |
| Database write fails during acceptance | Transaction rolled back; proposal kept as "accepted, not stored" and the reviewer alerted |
| Sender matches no approved shipper | Run pauses at the new shipper review; nothing is sent |
| Backend restarts mid-run | LangGraph resumes from the last persisted checkpoint |
| WebSocket disconnects | Frontend reloads history and resubscribes |

## 16. Testing strategy

- **Routing engine:** unit tests on the transit table, including the disconnected FAI and ANC component, lanes with no direct flight, requirement matching, route-limit edge cases, and each route priority setting.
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
- **Observability:** a test that confirms each run produces a Langfuse trace with the expected spans.

## 17. Build plan for the submission

Priority order, aiming for a working end-to-end path first:

1. Gmail round trip: app and pricing accounts, app password setup, a script that sends and reads one email. Do this first, because it depends on Google and cannot be fixed later.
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
| Gmail blocks, limits, or spam-filters the demo | Test the round trip first; keep a fallback that writes simulator replies directly into the inbox |
| Many integrated tools (React, FastAPI, LlamaIndex, LangGraph, Langfuse, Anthropic) plus Gmail and PostgreSQL take longer than the deadline | Build plan order above; start with the Gmail round trip and the routing engine, which have no dependencies on the rest |
| Langfuse or PostgreSQL does not run locally | Confirm Docker Compose starts both before writing any agent code |
| Spam or spoofed RFPs reach the review queue | Authentication and spam signals on the review form; no reply is sent until a human approves the sender |
| Audit trail grows large with full email text | Store the raw email once in `email_message`; `agent_step` holds only references and evidence spans |
| Scope exceeds the deadline | Build-plan order above; document the rest |

## 19. Assumptions and open questions

All assumptions are listed here. Items marked **(open)** need an answer from the client or the interviewer. Items marked **Decided** are working choices for this build and can be changed.

| # | Topic | Working assumption | Status |
|---|---|---|---|
| A1 | Pricing request scope | Pricing is requested per lane, including the route and requested services as context. | (open) Pricing per lane vs. per leg |
| A2 | Route limits | Routes have at most two legs. | (open) |
| A3 | Connection time | The transit days in the table are treated as the leg's own time, including ground handling. Connections add no extra time, and no buffer is modeled. A per-connection buffer, default zero, can be added later. A route's total transit is the sum of its legs. | Decided for this build; (open) confirm with the client |
| A4 | Route priority default | Fewest legs, then shortest total transit time. Changeable in the UI. | Decided for this build |
| A5 | Lowest-cost priority | Listed as an option but disabled until cost data is imported. | Decided for this build |
| A6 | Partial service availability | Lane goes to a human for review. It is not silently quoted without the unavailable service. | (open) |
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
| A19 | Email accounts | Free Gmail accounts: the app's inbox, one pricing team address, a test shipper account, and an optional test account for other senders. Each uses an app password over SMTP and IMAP. | Decided for this build; verify the setup before Monday |
| A20 | Simulated parties | The pricing team, a test shipper, and marketing or unknown senders are played by a simulator script that sends presaved emails from test accounts. Real shippers are not simulated. | Decided for this build |
| A21 | Shipper identity | A shipper is identified by its sender address, and a human approves each new one. Domain matches are suggestions only. | Decided for this build |
| A22 | Inbox scope | The inbox is general purpose and may receive mail unrelated to RFPs. Mail that isn't an RFP, pricing reply, or shipper reply is labeled `other` and shown to a human. | Decided for this build |
| A23 | Reference codes | Every RFP, lane, and proposal has a unique reference code included in every email we send. Format: `RFP-` plus four random characters; lanes add `-L` and a number; proposals use `PRP-`. Replies must carry the code to be matched automatically. | Confirmed by the client |
| A24 | Langfuse hosting | Self-hosted with Docker Compose, so nothing depends on a hosted account. | Decided for this build; confirm the Docker image runs locally |
| A25 | Route data | Routing uses only the transit table we're given. No live schedules or cost data. | Decided for this build |