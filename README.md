# AirQuote

<img src="images/logo.webp" alt="AirQuote logo" width="96" />

AirQuote (repo `rfp-response-automation`) helps an air-freight RFP Response Team turn a shipper's Request for Proposal into a routed, priced quote. AI agents do the work, people approve the key decisions, and the UI shows every agent step live.

Full design: [Design.md](Design.md) (v0.10; section 19 lists every assumption, section 20 the changes made while building).

**License:** PolyForm Noncommercial 1.0.0. No commercial use; for a commercial license, contact the owner, arpniksingh. See [LICENSE.md](LICENSE.md).

## Contents

- [Brief coverage](#brief-coverage)
- [Quick start](#quick-start)
- [Architecture](#architecture)
- [Repository structure](#repository-structure)
- [How route planning works](#how-route-planning-works)
- [1. Prerequisites](#1-prerequisites)
- [2. Install](#2-install)
- [3. Configure `.env`](#3-configure-env)
- [4. Email setup (Yahoo Mail)](#4-email-setup-yahoo-mail)
- [5. Anthropic and Langfuse](#5-anthropic-and-langfuse)
- [6. Run the app](#6-run-the-app)
- [7. First run walkthrough](#7-first-run-walkthrough)
- [8. Simulator](#8-simulator)
- [9. Tests, linting, and CI](#9-tests-linting-and-ci)
- [10. Switching email provider](#10-switching-email-provider)
- [11. Troubleshooting](#11-troubleshooting)
- [Auto mode](#auto-mode)
- [Assumptions](#assumptions)
- [Future scope](#future-scope)
- [License](#license)

## Brief coverage

Where each part of the challenge brief is handled.

| Brief asks for | Where it's met |
|---|---|
| Read RFPs: a lane table (origin, destination, tons, max days) plus the shipper's free-text email | Emailed: Claude reads the whole email in one call, the body and every attachment (CSV, Excel, PDF, Word, text), whatever mix of prose and tables (`tools/imports/documents.py`, `create_text_import`); a person confirms the lanes only when Claude is unsure. Uploaded tables: columns mapped by rules, then Claude (`tools/imports/`). Per-lane services read by Claude with a keyword cross-check (`nodes/parse_requirements.py`) |
| Use the client's transit table; no direct flight on every lane | Uploaded on **Imports**; multi-leg routes found by a deterministic search (`tools/routing/engine.py`, [How route planning works](#how-route-planning-works)) |
| Route per lane (sequence of airports) | `plan_routes` picks one route per lane; a person approves at **Checkpoint 1** |
| Which special requirements can and can't be met | Every route records services met and unmet, leg by leg; the quote states both |
| Ask the pricing team by email; they reply in free text | One request per RFP (`send_pricing_requests`); replies read by Claude: the body and every attachment (PDF, Word, text, CSV, Excel) in one call, with every lane of the RFP (`parse_pricing_replies`); follow-ups for missing lanes |
| Mock the pricing team's replies | Simulator (`scripts/simulator/`, `pricing/` scenarios) and the **Simulate pricing reply** button |
| Quote email per lane: route, services met / not met, price per ton | `draft_quote` (Claude), checked against stored lane facts, approved at **Checkpoint 2**, then sent |
| Send to the customer; on acceptance, set up a kickoff and log the proposal in SQL | Shipper reply classified (`classify_shipper_reply`); proposal, lanes and kickoff saved to Postgres in one transaction (`kickoff_and_persist`); `.ics` invite sent after approval |
| Make human intervention clear | Every human review (new sender, column mapping, requirements, infeasible lanes, both checkpoints, prices, emails to the shipper, kickoff) is an amber **Needs you** card with its own form; counts in the nav and status bar ([Auto mode](#auto-mode) lists what is always a person) |
| Agent orchestration panel | Docked on every page and a full page: every agent step with its source, reasoning, evidence and confidence, live over WebSocket (`components/OrchestrationPanel.tsx`) |
| Document assumptions | [Assumptions](#assumptions) below; full list in [Design.md §19](Design.md#19-assumptions-and-open-questions) |
| Run instructions, no secrets in the repo | [Quick start](#quick-start) and sections 1–7; `.env` is gitignored, `.env.example` has empty keys |

## Quick start

With [Docker Desktop](https://www.docker.com/products/docker-desktop/) installed:

```bash
git clone https://github.com/Arpnik/rfp-response-automation.git && cd rfp-response-automation
cp .env.example .env          # fill in the required keys (section 3)
docker compose up --build     # database, backend on :8000, UI on :5173
```

Open <http://localhost:5173>, then follow the [first run walkthrough](#7-first-run-walkthrough). For development with hot reload, see [section 6](#6-run-the-app).

## Architecture

```
          ┌─────────────────────── Browser: React UI (:5173) ───────────────────────┐
          │ Inbox · Imports · RFPs (checkpoint forms) · Shippers · Settings         │
          │ RFP workflow graph · Agent orchestration panel (right, collapsible)     │
          └──────────────┬──────────────────────────────────────┬───────────────────┘
                   REST /api/*                          WebSocket /api/steps/ws
                         │                                      │
┌────────────────────────▼──────────────────────────────────────▼───────────────────┐
│ backend/  FastAPI (:8000)                                                          │
│   routes → services (record decision, resume run) → WebSocket hub (live steps)    │
│   email poller thread, every EMAIL_POLL_SECONDS → ai_workflows inbox processing   │
└────────────────────────┬───────────────────────────────────────┬──────────────────┘
                         │                                       │
┌────────────────────────▼───────────────────────────────┐  ┌────▼──────────────────────┐
│ ai_workflows/                                          │  │ PostgreSQL (Docker)       │
│   LangGraph RFP graph, one thread per RFP reference:   │◄►│  app tables (SQLModel)    │
│     ingest → shipper → requirements → routes → CP1 →   │  │  agent_step audit trail   │
│     pricing → quote CP2 → shipper reply → kickoff      │  │  LangGraph checkpoints    │
│   tools: routing engine, imports + column mapping,     │  └───────────────────────────┘
│          triage, references, shipper matching          │──► Anthropic (Claude, via LlamaIndex)
│   integrations/email: SMTP sender, IMAP reader,        │──► Langfuse Cloud, or logs/traces.log
│          provider presets (config.py)                  │◄─► Mail provider (Yahoo by default):
└────────────────────────────────────────────────────────┘      app inbox + pricing team
models/            every Pydantic / SQLModel model, shared by all of the above
scripts/simulator/ plays the pricing team (real mailbox or inject), shippers and others (inject)
```

- **Email in:** the poller reads the app mailbox over IMAP. Each email is stored once and triaged (references, then rules, then Claude). It then starts an RFP run or resumes the run it belongs to.
- **Email out:** one outbox adds the reference code to the subject, an `X-RFP-Ref` header, and a footer.
- **Humans:** where a decision is needed, the graph pauses at a checkpoint. The UI shows its form, and the backend resumes the graph once the decision is saved.
- **Shippers** are never configured. They are discovered from incoming mail, and a person approves each new sender.
- **Email provider:** picked from each account's address (`@yahoo.com` → Yahoo, `@gmail.com` → Gmail, …). Only `ai_workflows/integrations/email/config.py` knows about providers ([section 10](#10-switching-email-provider)).

## Repository structure

```
rfp-response-automation/
├── ai_workflows/                 # the agents: LangGraph graph, LLM calls, tools
│   ├── graphs/                   #   RFP graph and its runner (one thread per RFP)
│   ├── nodes/                    #   one file per graph step (triage, plan_routes, draft_quote, …)
│   ├── llm/                      #   Claude client and prompts/*.txt (versioned)
│   ├── tools/                    #   deterministic logic
│   │   ├── routing/              #     transit graph and route engine
│   │   ├── imports/              #     CSV/Excel reading, column mapping, validation
│   │   ├── requirements/         #     service keyword rules
│   │   ├── triage/               #     email labelling rules
│   │   ├── references/           #     RFP-/PRP- reference codes
│   │   └── shipper_matching/
│   ├── integrations/             #   email (SMTP/IMAP, provider presets), calendar (.ics)
│   ├── observability/            #   agent-step audit trail, Langfuse / local trace log
│   ├── persistence/              #   database session and queries
│   └── tests/
├── backend/                      # FastAPI: REST, WebSocket, email poller
│   ├── app/
│   │   ├── routes/               #   inbox, rfps, imports, shippers, settings, steps, dev
│   │   ├── services/             #   checkpoints, progress, runtime (the graph runner)
│   │   ├── realtime/             #   WebSocket hub for live steps
│   │   └── persistence/
│   ├── tests/
│   └── Dockerfile
├── frontend/                     # React + TypeScript (Vite, Tailwind, React Query)
│   ├── src/
│   │   ├── pages/                #   Inbox, Imports, RFPs, Shippers, Orchestration, Settings
│   │   ├── components/           #   checkpoint forms, progress graph, orchestration panel, ui
│   │   ├── api/                  #   REST client, types, WebSocket
│   │   └── lib/
│   ├── nginx.conf
│   └── Dockerfile
├── models/                       # every Pydantic / SQLModel model, shared by all packages
│   ├── api/  (request/, response/)
│   ├── db/                       #   database tables
│   ├── domain/                   #   enums and domain types
│   ├── llm/                      #   structured LLM outputs
│   ├── config/                   #   settings from .env, user settings
│   └── workflow/                 #   graph state
├── scripts/
│   ├── simulator/                # email simulator; scenarios/{pricing,shipper,other,suites}/
│   └── hooks/                    # pre-commit helpers
├── data/Air_Freight_RFP_Mock_Data.xlsx   # mock RFP + transit table
├── .github/workflows/ci.yml
├── docker-compose.yml
├── .env.example
├── pyproject.toml / uv.lock      # uv workspace
└── Design.md
```

## How route planning works

From a transit-table upload to a chosen route per lane, in four stages:

1. A transit table is imported into an in-memory flight graph.
2. An RFP arrives, and each lane's required services are worked out.
3. Every route is found and checked against the lane's needs.
4. A person reviews and approves the routes.

Only stage 2 uses the LLM, and only to read the RFP. Flight services are read with fixed rules, and routing is deterministic: the same graph, lane, and settings always give the same routes.

### Special services

Six fixed services (`models/domain/enums.py`): `STANDARD_GENERAL_CARGO`, `FRAGILE_HANDLING`, `DANGEROUS_GOODS`, `HIGH_VALUE_SECURITY`, `OVERSIZED_CARGO`, `TEMPERATURE_CONTROLLED_2_8C`.

Flights and lanes are both reduced to this list, so matching is an exact comparison. Every flight is assumed to carry standard general cargo, so it never blocks a route.

### Stage 1: Import the transit table

Code: `ai_workflows/tools/imports/`, `ai_workflows/tools/routing/transit.py`.

1. **Upload** a table on **Imports** as *Transit table*: CSV, Excel, a delimited `.txt`, or a table inside a `.docx` or PDF (read with `pdfplumber`, no AI). If a file has several sheets or tables, pick one. Emailed RFP and pricing attachments use the same reader.
   - An RFP with **no table** (a letter, an email body) is read by Claude, and you confirm the lanes next to the text (skipped in auto mode when Claude is confident). If Claude can't read it, it says why and you enter the lanes.
   - A pricing reply Claude can't read goes to **Pricing review** with the reason.
2. **Map columns** (origin, destination, transit days, services).
   - **Rules first** (`mapping.py`): headers are normalised and compared with known names.
   - **LLM for the rest** (`service.py`, `map_sheet`): unmatched headers go to Claude in one call, with up to five sample values each. Claude returns a field (or none), a confidence, and a reason.
   - **Review when unsure:** the import waits for a person if a mapping is below `TRIAGE_MIN_CONFIDENCE` (0.85) or a required field has no column.
   - The LLM only matches **headers**, never which services a flight offers.
3. **Validate rows** (`validate.py`). The services cell is split on `,` `;` `|` `/` or new lines, and each name is matched with patterns (`services.py`): "hazmat"/"DG" → dangerous goods, "reefer"/"2-8C" → temperature controlled. Unknown service names reject the row, reported by row number. Nothing is dropped silently.
4. **Load into the graph** (`load_transit_table`). Valid rows are saved as `flight` rows and added to the in-memory graph (airport → outgoing flights). Routing reads only this graph, which is rebuilt from the database on startup.
5. **Several tables** (`tools/routing/graph.py`). Every valid upload is in the graph; for the same origin→destination pair, the **newest** upload wins.
   - **Settings → Transit tables:** invalidate an upload to remove its flights (older ones for those pairs come back); re-validate to add it again.
   - Chosen routes don't change; new RFPs and re-plans use the updated graph.
   - An RFP that reaches routing with no table loaded pauses at *Transit table required* and continues once one is loaded.

### Stage 2: Work out what each lane needs

Code: `ai_workflows/nodes/parse_requirements.py`, `ai_workflows/tools/requirements/keywords.py`.

Each lane has an origin, a destination, a maximum transit time, and a free-text note (e.g. *"dangerous-goods handling on every leg"*). The note comes from the table's requirements column. Without one, it is the shipper's whole request: the email body plus any attached `.txt`, `.docx` or `.pdf` (or the text pasted when uploading). That shared text is sent once per batch, and Claude takes only what concerns each lane's origin and destination.

1. **LLM extraction:** lanes go to Claude in batches of 20. For each lane it returns the required services, notes, a confidence, and any ambiguous phrases.
2. **Keyword cross-check:** fixed patterns read the same note. They only answer when every request matches a known phrase and nothing is negated or hedged ("no special handling", "maybe fragile").
3. **Requirement confirmation:** a person confirms a lane on the RFP page when Claude's confidence is low, it flags an ambiguous phrase, it returns nothing, or it disagrees with the keyword rules. Nothing is guessed.

### Stage 3: Find and check every route

Code: `ai_workflows/tools/routing/engine.py` (`route_lane`), called per lane from `ai_workflows/nodes/plan_routes.py`.

**Settings → Routing:** **max legs** (default 2, set with − / + from 1 to 15) and **route priority** (*fewest legs, then shortest time* or *shortest time, then fewest legs*).

For each lane:

1. **Find paths** (`enumerate_paths`) with an **iterative-deepening depth-first search** over the transit graph (airport → flights leaving it). It lists every path from origin to destination with no repeated airport and at most *max legs* flights.
   1. **Distances to the destination first** (`_distances_to`). Walking the flights backwards from the destination, a breadth-first search gives the fewest legs still needed from each airport, and Dijkstra gives the fewest days. An airport that can't reach the destination is never entered.
   2. **One DFS per leg count.** For `k` = the fewest legs possible up to *max legs*, a DFS (`walk`) starts at the origin and keeps only paths of exactly `k` legs: take a flight, move to its airport, go deeper; at a dead end, step back and try the next flight. So all 1-leg routes are found, then all 2-leg routes, and so on: the order of a breadth-first search, with the memory of a DFS (only the current path is held).
   3. **Pruning at every step.** A flight is skipped if its airport is already on the path, if *legs used + fewest legs still needed > k*, or if *days used + fewest days still needed > the lane's maximum*. A path that can't finish in time is cut as early as possible, because the number of paths grows about 3.5× per extra leg.
   4. **Caps.** At most 500 paths and 200,000 search steps per lane, so no lane can stall planning. Short paths come first, so a cap drops only the longest ones.
   5. **Nothing good is lost to the cap.** If the lane needs special services, the search runs first over only the flights offering all of them, then over all flights (near misses). The fastest route, and the fastest with every service, are always added (`fastest_path`).
   - **Measured:** on the mock table, 1,900 test lanes route in under 8 s at any limit from 1 to 15, and the chosen route matched a brute-force search in all 18,240 checks.
2. **Check each path** (`evaluate_path`).
   - **Time:** legs' transit days are summed and compared with the lane's maximum.
   - **Services:** a service is met only if **every leg** offers it, so "including connecting flights" is always enforced.
   - **Feasible** = on time and no unmet service.
3. **Rank and choose:** sort by route priority (path text breaks ties, so results repeat). The first feasible path is selected. Every path is saved as a `route` row so a person can switch later.
4. **Nothing feasible:** the lane is marked infeasible with the reason (no path within the leg limit, all too slow, or on time but missing a service) and its 3 **nearest misses** (fewest missing services, then fewest days over, then route priority).

Each result and its rule go to the orchestration log and Langfuse.

Example from the mock data, max legs 2:

| Lane | Needs | Result |
|---|---|---|
| MEX → CDG | DG on every leg, ≤ 11 days | Direct flight with DG, 11 days → **routed** |
| DFW → MEX | High-value security on every leg, ≤ 17 days | DFW → YYZ → MEX, 15 days → **routed** |
| FRA → MEX | DG **and** oversized on every leg, ≤ 13 days | No path offers both in time → **infeasible** |

### Stage 4: People review the routes

1. **Lane override (only for infeasible lanes):** accept a near-miss route (knowingly missing a service or the deadline) or decline the lane. Undecided lanes are declined.
2. **Route plan approval (Checkpoint 1):** approve, switch a lane's route, decline a lane, **re-plan** after changing routing settings, or reject the RFP.
   - **Auto mode** (Settings, off by default) skips this checkpoint only when every lane was fully routed by the agent, on time and with every service. The skip is logged as `auto_approve`. Uncertain cases and every email to the shipper still wait for a person.
3. **Pricing:** routed lanes get references (`RFP-XXXX-L01`, …) and a pricing request goes to the pricing team. With no routable lane, the RFP ends.
4. **Price checks:** a price per ton must be > 0.
   - From the pricing team: a bad price is kept for the audit trail but marked *unclear*, and the lane goes to pricing review.
   - Typed by a person: refused (API 422 naming the lane; the form shows the error).

## 1. Prerequisites

| Tool | Version | Install (macOS) |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | latest | `brew install uv` |
| Python | 3.12 (`.python-version`) | installed by uv |
| Docker Desktop | recent | <https://www.docker.com/products/docker-desktop/> |
| Node.js | 22 (`frontend/.nvmrc`) | `brew install nvm`, then `nvm install 22` |
| Git | any | `xcode-select --install` |

You also need two mailboxes (section 4) and an Anthropic API key (section 5). Langfuse is optional.

## 2. Install

```bash
git clone https://github.com/Arpnik/rfp-response-automation.git
cd rfp-response-automation
uv sync                                   # Python 3.12, workspace packages, dev tools
(cd frontend && nvm use 22 && npm ci)     # frontend packages
uv run pre-commit install                 # linters before each commit
cp .env.example .env                      # then fill it in (next section)
```

Only Docker is needed for the [quick start](#quick-start); the rest is for local development.

## 3. Configure `.env`

`.env` is gitignored; never commit it. The app starts with an empty `.env`, but it can't do its job without the **required** keys.

**Required**

| Key | What to set | Without it |
|---|---|---|
| `ANTHROPIC_API_KEY` | Your Anthropic API key (section 5) | Every AI step goes to a person |
| `APP_EMAIL` | The client's inbox: the app reads and sends from it | No email in or out |
| `APP_EMAIL_PASSWORD` | That account's **app password** (section 4) | No email in or out |
| `PRICING_EMAIL` | The pricing team's address: requests go here, and only replies from it are trusted as prices | Pricing can't run |

**Needed for some features**

| Key | When | Default |
|---|---|---|
| `PRICING_EMAIL_PASSWORD` | Simulator replies as the pricing team from the real mailbox | empty: simulator injects instead |
| `DEV_EMAIL_INJECTION` | Simulator injects shipper and other emails. Set `false` outside development. | `true` |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Tracing to Langfuse Cloud | empty: traces go to `logs/traces.log` |
| `LANGFUSE_HOST` (or `LANGFUSE_BASE_URL`) | Must match your keys' region: `https://cloud.langfuse.com` (EU) or `https://us.cloud.langfuse.com` (US) | EU |
| `LANGFUSE_PROJECT_ID` | Links each UI step to its trace | empty |
| `EMAIL_SMTP_*`, `EMAIL_IMAP_*` | Only for a mail domain without a preset (section 10) | from the address |

**Defaults that usually stay as they are**

| Key | Default |
|---|---|
| `DATABASE_URL` | `postgresql+psycopg://rfp:rfp@localhost:5432/rfp` (the Docker database; Docker Compose switches it to the `db` container) |
| `LLM_MODEL` | `claude-sonnet-5-5` |
| `LLM_EFFORT` | `medium` (`low` … `max`) |
| `LLM_MAX_TOKENS`, `LLM_MAX_RETRIES`, `LLM_TEMPERATURE` | `8192`, `1`, `0` |
| `TRIAGE_MIN_CONFIDENCE` | `0.85`: below it, an LLM answer goes to a person |
| `EMAIL_POLL_SECONDS` | `30` |
| `TRACE_LOG_DIR`, `TRACE_LOG_MAX_MB`, `TRACE_LOG_BACKUPS` | `logs/`, `10`, `5` |
| `MAX_FILE_MB` | `25`: bigger uploads are refused; an email with a bigger attachment is held for review until labelled |
| `MAX_EMAIL_ATTACHMENTS_MB` | `25`: all attachments of one outbound email together |

Shippers are **not** configured anywhere; they are discovered from mail arriving in `APP_EMAIL`.

## 4. Email setup (Yahoo Mail)

Two accounts: **app** (the client's inbox) and **pricing** (the pricing team). Each needs an **app password**, because Yahoo blocks normal passwords for other apps. For each account:

1. Create it at <https://login.yahoo.com/account/create> (or reuse one).
2. Open <https://login.yahoo.com/account/security> → **Generate app password**, name it (e.g. `rfp-app`), and generate. Turn on 2-step verification first if asked.
3. Copy the 16-letter password (shown once; spaces are fine).
4. Add both accounts to `.env`:

   ```dotenv
   APP_EMAIL=acme-rfp-app@yahoo.com
   APP_EMAIL_PASSWORD=abcdefghijklmnop
   PRICING_EMAIL=acme-rfp-pricing@yahoo.com
   PRICING_EMAIL_PASSWORD=qrstuvwxyzabcdef
   ```

5. Check the round trip (app → pricing → reply read by the app):

   ```bash
   uv run python -m scripts.simulator.roundtrip
   ```

   It prints the servers used, then `PASSED`. If it warns about spam (Yahoo's **Spam** folder, `Bulk` over IMAP), mark the message **Not spam** and run it again.

IMAP and SMTP are on by default in Yahoo. Other providers work the same way ([section 10](#10-switching-email-provider)).

## 5. Anthropic and Langfuse

**Anthropic (required):** at <https://console.anthropic.com> → **API keys**, create a key and put it in `ANTHROPIC_API_KEY`.

**Langfuse Cloud (optional):**
1. Create a project at <https://cloud.langfuse.com>.
2. **Project settings → API keys:** create a key pair and copy it into `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`.
3. Set `LANGFUSE_HOST` to your project's region (EU keys only work on `cloud.langfuse.com`, US keys on `us.cloud.langfuse.com`).
4. Optional: copy the project ID from the URL (`…/project/<id>/…`) into `LANGFUSE_PROJECT_ID`.

The backend checks the keys on startup; if they fail, `GET /api/config` (`tracing_error`) and the backend log say why.

**Without Langfuse,** every trace is written as a JSON line to `logs/traces.log` (rotating at 10 MB, 5 backups). Lines carry `trace_id` (as shown in the orchestration panel) and `session_id` (the RFP reference):

```bash
grep '"session_id": "RFP-7K2M"' logs/traces.log | jq .
```

A run that can't reach Langfuse is written there too.

## 6. Run the app

**Option A: Docker only**

```bash
docker compose up --build     # db, backend on :8000, UI on http://localhost:5173 (nginx)
```

**Option B: local processes, for development (hot reload)**

Three terminals at the repo root:

```bash
docker compose up -d db                              # 1. database
uv run uvicorn backend.app.main:app --reload         # 2. API on :8000 (docs at /docs); creates tables
cd frontend && nvm use 22 && npm run dev             # 3. UI on http://localhost:5173
```

The dev server forwards `/api` (including WebSockets) to :8000; set `BACKEND_URL` to change that.

**Check it's working:** open <http://localhost:5173>. The status bar at the bottom shows whether Claude is configured, the email poller's state, flights loaded, where traces go, and the confidence threshold.

**Stop and reset**

```bash
docker compose down                                  # stop (data stays in a volume)
uv run python -m backend.app.manage reset-db         # delete ALL app data and recreate tables
```

## 7. First run walkthrough

1. **Load the transit table:** on **Imports**, upload `data/Air_Freight_RFP_Mock_Data.xlsx` as *Transit table*, pick the *Transit Table* sheet, and confirm the mapping if asked. The status bar shows the flight count.
2. **Start an RFP**, any of:
   - email the sample sheet to `APP_EMAIL` from a mailbox you own,
   - `uv run python -m scripts.simulator run shipper/new_rfp`,
   - upload an RFP sheet on **Imports** → *Start an RFP from this file* (paste the shipper's request text if the sheet has no requirements column).
3. **Work the checkpoints.** Each shows as an amber **Needs you** card on the RFP page, in this order: new sender review → column mapping → requirement confirmation → infeasible lanes → **Checkpoint 1** (route plan) → pricing review → **Checkpoint 2** (quote) → clarification / answer emails → kickoff approval.
4. **Price the lanes:** reply from the pricing mailbox, run a `pricing/` scenario, or click **🧪 Simulate pricing reply** (dev only). For missing lanes, **Send follow-up** or enter prices by hand.
5. **Send the quote** at Checkpoint 2. A code check compares the draft with the stored lane facts and lists any lane whose reference, route, price or unmet services are missing (a warning; you can still approve). Then reply as the shipper (from the RFP's mailbox, or `shipper/accept`). On acceptance, the proposal (quoted and declined lanes) is stored and a kickoff invite (`.ics`) waits for approval.
6. **Follow progress** in the **Workflow progress** card: stages coloured by status (green done, blue running, amber needs you, violet waiting for email, red failed, grey stopped). **Show full flowchart** draws every node, with the taken path solid and the end state labelled. Click a stage for its steps, errors (**Retry**), checkpoint form, and emails.
7. **Watch the agents** in the **Agent orchestration** panel on the right: each step's source, reasoning, evidence, and confidence. **⌄** collapses it to a bar; **⤢** opens the full page.
8. **Check the Inbox:** every email with its label and reasoning. Label *Needs review* emails by hand, or **↻ Reprocess** a reply that was misread.

Sending needs the app mailbox. Without it, a run pauses with an error at its first outgoing email.

## 8. Simulator

> **Sample files and a step-by-step test guide** (RFPs as Excel, Word and PDF tables, written requests, price replies, shipper replies): [data/samples/README.md](data/samples/README.md).

The simulator plays the pricing team, shippers, and other senders. Scenarios are in `scripts/simulator/scenarios/{pricing,shipper,other,suites}/`. The backend must be running: reference codes and prices are filled in from its data.

```bash
uv run python -m scripts.simulator list                                  # all scenarios
uv run python -m scripts.simulator run shipper/new_rfp                   # run one
uv run python -m scripts.simulator run pricing/with_reference --rfp RFP-7K2M   # target an RFP
uv run python -m scripts.simulator run pricing/unusual_unit --dry-run    # print, don't send
```

<details>
<summary><b>Test the full flow with the simulator (step by step)</b></summary>

<br />

Start the app ([section 6](#6-run-the-app)) and load the transit table ([section 7](#7-first-run-walkthrough), step 1). Each scenario targets the latest RFP waiting for it, unless you pass `--rfp`.

| Step | Run | Then, in the UI |
|---|---|---|
| 1. New RFP | `run shipper/new_rfp` | Inbox shows it as *RFP*; approve the new sender on the RFP page |
| 2. Route plan | — | Confirm any requirements, then approve **Checkpoint 1** |
| 3. Prices | `run pricing/with_reference` | Lanes get prices; approve pricing review if one appears |
| 4. Quote | — | Approve **Checkpoint 2**; the quote is "sent" |
| 5. Decision | `run shipper/accept` | Proposal accepted; approve the kickoff invite |

The RFP's flowchart should now end in **✓ Accepted by …**.

**Edge cases to try** (start each from a fresh RFP):

| Scenario | What it checks |
|---|---|
| `pricing/missing_lane` | One lane unpriced → follow-up or manual price |
| `pricing/no_reference` | Prices matched to lanes by airports |
| `pricing/unusual_unit` | Price per kg → marked unclear, sent to pricing review |
| `shipper/reject_with_reason`, `shipper/reject_no_reason` | Rejection, reason stored or null |
| `shipper/question`, `shipper/no_reference`, `shipper/accept_conditional` | Answer / clarification emails for approval |
| `shipper/rfp_none_feasible`, `rfp_all_feasible`, `rfp_hedged_requirements`, `rfp_unclear_airports` | Routing and requirement checkpoints |
| `shipper/rfp_colleague_address`, `other/new_rfp_unknown_sender` | Sender matching and review |
| `other/marketing`, `other/rfp_spf_fail --via inject` | Triage: ignored, or held for review |
| `suites/several_rfps` | Several RFPs at once |

</details>

<details>
<summary><b>How scenarios are sent, and adding your own</b></summary>

<br />

- **Pricing scenarios** are sent from the pricing mailbox when `PRICING_EMAIL_PASSWORD` is set (`--via email`, or the default `--via auto`), otherwise injected. `PRICING_EMAIL` must be set either way.
- **Shipper and other scenarios** are always injected through the dev-only `POST /dev/inject-email` (needs `DEV_EMAIL_INJECTION=true`). A shipper reply is injected from the RFP's sender address, so it links to the proposal.
- **A real shipper:** email an RFP sheet to the app inbox from any account you own, then reply to the quote from that account.

**Adding a scenario:** copy a file in the right folder and keep its layout:
- header lines: `description`, `from`, `subject`, `needs`, and optionally `attachment`, `address`, `spf`/`dkim`/`dmarc`/`spam`
  - `attachment`: `rfp_sample rows=8,15,22` (rows of the mock sheet; ranges like `1-5` work) or `rfp_custom preset=unclear_airports` (see `CUSTOM_RFPS` in `scripts/simulator/attachments.py`)
  - `address`: `unknown` (a new sender) or `colleague` (another address at the shipper's domain)
- a `---` line, then the body.

Placeholders such as `{{rfp_ref}}`, `{{proposal_ref}}`, `{{lane_prices}}`, and `{{lane_prices_missing_last}}` are filled in from the running app.

</details>

## 9. Tests, linting, and CI

```bash
uv run pytest                     # Python tests (SQLite, fake Claude, fake mailbox; no network)
cd frontend && npm test           # frontend unit tests
cd frontend && npm run build      # type check + production build
```

**pre-commit** runs on staged files before each commit and fixes what it can (if it changes a file, review and stage it again). Run all hooks with `uv run pre-commit run --all-files`.

| Language | Tools |
|---|---|
| Python | ruff (lint + format), mypy |
| TypeScript / React | Prettier, ESLint, tsc (needs Node 22) |
| Everything | whitespace, YAML/TOML/JSON syntax, merge markers, large files, private keys |

**CI** (`.github/workflows/ci.yml`), on every push and pull request to `main`: pre-commit on all files, Python tests, and the frontend checks and build.

## 10. Switching email provider

There is no provider setting: servers are picked from each address. Provider details live only in `ai_workflows/integrations/email/config.py`.

| Address domain | Servers |
|---|---|
| `yahoo.*`, `ymail.com`, `rocketmail.com` | Yahoo Mail |
| `gmail.com`, `googlemail.com` | Gmail |
| `aol.*` | AOL Mail |
| `icloud.com`, `me.com`, `mac.com` | iCloud Mail |
| `zoho.com`, `zohomail.com` | Zoho Mail |
| `fastmail.com`, `fastmail.fm` | Fastmail |

**To switch:** put the new addresses and app passwords in `.env` (the two accounts may use different providers), restart the backend, and run `uv run python -m scripts.simulator.roundtrip`.

**Any other domain** (e.g. a company domain): add its servers to `.env`. They apply to both accounts and override presets.

```dotenv
EMAIL_SMTP_HOST=smtp.example.com
EMAIL_SMTP_PORT=465
EMAIL_SMTP_SECURITY=ssl        # ssl (usually 465) or starttls (usually 587)
EMAIL_IMAP_HOST=imap.example.com
EMAIL_IMAP_PORT=993
# EMAIL_SPAM_FOLDER=Junk       # normally detected automatically
```

To support a domain permanently, add it to `PRESETS` and `DOMAINS` in `config.py`. OAuth-only providers (Outlook.com, Microsoft 365) aren't supported yet.

## 11. Troubleshooting

<details>
<summary><b>Common problems and fixes</b></summary>

<br />

| Symptom | Fix |
|---|---|
| `Yahoo Mail rejected the login` | Use an **app password**, not your normal one. Generate a new one if it was revoked. |
| Status bar: `Email poller: disabled` | `APP_EMAIL` / `APP_EMAIL_PASSWORD` empty, or the domain has no preset and no `EMAIL_*_HOST` (hover for the reason). Fix `.env`, restart the backend. |
| Status bar: `Email poller: stopped` | The mail server refused the connection; the red step in the orchestration panel has the message. Fix it, restart the backend. |
| A run stopped at a step that sends email | Mailbox not configured or sending failed. Fix it, then **Retry** on the RFP page. |
| Emails land in spam | Common for new accounts. Mark them **Not spam**; the round-trip check reports it. |
| Every AI step goes to a person | `ANTHROPIC_API_KEY` missing or invalid (status bar: `No ANTHROPIC_API_KEY`). |
| A reply was misread (e.g. reference typed as `PRP - 3DP4`) | Open it in the Inbox and click **↻ Reprocess email**. If it's greyed out, the ⓘ says why. |
| `relation … does not exist` after pulling | `uv run python -m backend.app.manage reset-db` |
| No traces in Langfuse | Keys empty or refused, usually a region mismatch (US keys need `LANGFUSE_HOST=https://us.cloud.langfuse.com`). `GET /api/config` shows `tracing_error`. Traces go to `logs/traces.log` meanwhile. |
| ESLint crashes in the commit hook | Node older than 22: `nvm install 22`. |
| Simulator: `Can't reach the backend` | Start the backend first ([section 6](#6-run-the-app)). |

</details>

## Auto mode

Turn it on with the **Auto mode** switch on **Settings**. It is off by default. Auto mode lets the agent skip **two** human reviews, and only when there is no doubt. Everything else works the same with it on or off.

**What auto mode skips (only when its condition holds)**

| Step | Skipped when | Otherwise |
|---|---|---|
| **Lane services** (ambiguous wording, or Claude and the keyword rules disagree) | Claude's confidence is at least 0.85. Every service found is used: Claude's required and possible services, plus any the keyword rules found | **Requirement confirmation**, with all of them pre-ticked |
| **Route plan (Checkpoint 1)** | Every lane has a route that meets all its services and its maximum transit time | Checkpoint 1 waits for approval |

Each skipped review is logged in **Agent orchestration** (e.g. an *auto_approve* step, or a lane marked *llm_auto*), with the reason it would have needed a person.

**Always automatic, with or without auto mode**
- Reading the inbox and labelling each email, when confident.
- Reading a shipper's lanes (Claude reads the whole email), when Claude's confidence is at least 0.85, every lane is complete and valid, and nothing was cut off for length. Otherwise a person checks the lanes in the editable table, next to the email.
- Mapping known columns and validating rows (uploaded files).
- Reading each lane's services, when Claude and the keyword rules agree with confidence.
- Finding and ranking routes.
- Sending the pricing request once the route plan is approved.
- Reading pricing replies (body and every attachment), when Claude's confidence is at least 0.85. Below it, or if Claude can't read the reply, the prices go to **pricing review**.
- Drafting the quote and checking it against the stored lane facts.
- Reading the shipper's reply.
- Saving the accepted proposal.

**Always a person, even in auto mode**
- A new or unknown sender.
- An email the agent couldn't label confidently.
- A column mapping it isn't sure of.
- Lanes with no feasible route (decline, or pick a partial route).
- Missing or unclear prices, and pricing follow-ups.
- Every email to the shipper: quote (Checkpoint 2), clarification, answer, and kickoff invite.

## Assumptions

The full list, with what is still open to confirm with the client, is in [Design.md §19](Design.md#19-assumptions-and-open-questions).

1. **One currency and unit.** Prices are per metric ton, in USD unless stated. A price must be a number above 0. Per-kg, ranges, conditional, or missing prices are marked *unclear* and never converted or guessed. A lane's total is price per ton × tons.
2. **Flights are routes, not schedules.** A route's transit time is the sum of its legs' transit days, with no waiting time for connections, dates, or capacity limits. Routes never revisit an airport, and have at most **2 legs** by default (1 to 15 in Settings).
3. **Route choice is fixed rules, not AI.** A lane is routable only if the total time is within its maximum **and every requested service is offered on every leg**. Among those routes the app picks the **fewest legs, then the shortest time** (the other order can be set in Settings). *Lowest cost* is off because no cost data exists. When several transit tables cover the same airport pair, the newest upload wins.
4. **Six fixed services.** Requirements and flight services both map to the 6 services in `models/domain/enums.py`. *Standard general cargo* is assumed on every flight, so it never blocks a route. Wording that doesn't map clearly (e.g. "keep cool if possible") is never guessed: a person confirms it.
5. **The AI reads text; it never decides alone when unsure.** Claude is used only for reading: email triage, column names it can't match, requirements, lanes from text with no table, price replies, shipper replies, and drafting emails. Any result below the **0.85 confidence** threshold, or one Claude flags as ambiguous or can't parse, goes to a person.
6. **People approve everything that leaves the building.** Nothing is sent to a shipper without a human approving it: quote, clarification, answer, or kickoff invite. Other required stops:
   - a new sender;
   - lanes with no feasible route (decline, or pick a partial route);
   - the route plan (Checkpoint 1), unless auto mode is on and every lane routed cleanly;
   - unclear lane services, unless auto mode is on and Claude is confident; then every required and possible service is used;
   - missing or unclear prices.

   A quote whose text doesn't match the stored lane facts gets a warning, but can still be approved.
7. **References tie emails together.** Each RFP, lane, and proposal gets a code (`RFP-XXXX`, `RFP-XXXX-L01`, `PRP-XXXX`). Replies are matched by these codes, or by airports when a pricing reply has none. A shipper's decision is only trusted from that RFP's sender, and prices only from the single `PRICING_EMAIL` address. Anything else goes to Inbox review.
8. **Pricing replies can be partial or repeated.** For each lane, the latest price wins. Lanes still missing get up to **2 follow-ups**, then a person enters the price or declines the lane. The pricing team's replies are mocked: the simulator, the *Simulate pricing reply* button, or `send.py`.
9. **The quote covers every requested lane.** Lanes that can't be served appear as *declined*, with their reason, and only quoted lanes are counted as accepted. A shipper's acceptance covers the whole proposal; a conditional or unclear reply gets a clarification email instead of a guess.
10. **Kickoff and storage.** On acceptance the proposal, lanes, and kickoff are saved to Postgres in one transaction. The kickoff is the time the shipper proposed, or by default **2 days after acceptance at 10:00 UTC**. "Setting up" the meeting means emailing an `.ics` invite after a person approves it; no calendar account is booked.
11. **Input formats.** An RFP is a table (CSV, Excel, or a table in `.txt`, `.docx` or PDF) with the shipper's request as free text: a requirements column, the email body, or an attached `.txt`/`.docx`/`.pdf`. Column names may differ; they are mapped, and a person confirms when unsure.
12. **One row, one lane.** Each RFP row is its own lane, even if two rows share an origin and destination.
13. **Airport codes are not looked up.** A code only has to be 3 letters. A code that isn't in any transit table (a typo, or an airport the client doesn't serve) gives "no route", and the lane goes to a person.
14. **The transit table is the only flight data.** It is uploaded in the UI (nothing is seeded); several uploads add up, and the newest wins for the same airport pair. An RFP waits until one is loaded.
15. **One team, no login.** One RFP Response Team uses the app. Reviewers type their name, which is recorded with each decision.
16. **Real mailboxes, simulated parties.** The app sends and reads real email (Yahoo by default). The pricing team, shippers and other senders are played by the simulator; you can also act as a shipper from your own mailbox.

## Future scope

1. **Fixed reply format for the pricing team:** a set email template for approved prices, so replies are read by rules instead of the LLM.
2. **Better email templates:** HTML emails with lane and price tables, for quotes, pricing requests, and follow-ups.
3. **Microsoft 365 / Outlook support:** OAuth sign-in for providers that don't allow app passwords.
4. **Database migrations** (Alembic), so upgrades keep data instead of needing `reset-db`.
5. **User accounts and roles:** real sign-in, with approvals limited by role instead of a chosen reviewer name.
6. **Several pricing-team addresses:** a trusted list instead of the single `PRICING_EMAIL`.
7. **Airport code lookup:** check codes against an IATA list and suggest fixes for typos (e.g. `JKF` → `JFK`).
8. **Several backend processes:** a reload signal so each process's in-memory transit graph picks up new uploads.

## License

[PolyForm Noncommercial License 1.0.0](LICENSE.md): free for noncommercial use (personal, study, research, charities, schools, public bodies). **Commercial use is not permitted**; for a commercial license, contact the owner, arpniksingh.
