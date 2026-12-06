# AirQuote

<img src="images/logo.webp" alt="AirQuote logo" width="96" />

AirQuote (repository `rfp-response-automation`) is an AI-assisted app that helps an air-freight client's RFP Response Team turn a shipper's Request for Proposal into a priced, routed quote, with humans approving key decisions and a live view of what the AI agents are doing.

See [Design.md](Design.md) for the full design (v0.8; section 20 lists the changes made while building).

**License:** PolyForm Noncommercial 1.0.0. Commercial use is not permitted; for a commercial license, contact the owner, arpniksingh. See [LICENSE.md](LICENSE.md).

## Contents

- [Architecture](#architecture)
- [Repository layout](#repository-layout)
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
- [License](#license)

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

- **Email in:** the poller reads the app mailbox over IMAP. Each new email is stored once, then triaged: references first, then rules, then Claude. It then starts an RFP run or resumes the run it belongs to.
- **Email out:** everything the app sends goes through one outbox. The outbox adds the reference code to the subject, an `X-RFP-Ref` header, and the footer.
- **Humans:** wherever the graph needs a decision, it pauses at a checkpoint. The UI shows a form for it, and the backend resumes the graph once the decision is recorded.
- **Shippers** are never configured. They are discovered from mail arriving in the app inbox, and a person approves each new sender.
- **Email provider:** worked out from each account's address. A `@yahoo.com` address uses Yahoo's servers, a `@gmail.com` address Gmail's, and so on. Only `ai_workflows/integrations/email/config.py` knows about providers (section 10).

## Repository layout

| Folder | What it holds |
|---|---|
| `frontend/` | React + TypeScript UI (Vite, Tailwind, React Query) |
| `backend/` | FastAPI app: REST, WebSocket, background email poller |
| `ai_workflows/` | LangGraph graph, LlamaIndex LLM calls, routing, imports, triage, email, persistence |
| `models/` | Every Pydantic / SQLModel model, shared by all of the above |
| `scripts/simulator/` | Email simulator; scenarios split into `pricing/`, `shipper/`, `other/`, `suites/` |
| `scripts/hooks/` | Helpers used by the pre-commit hooks |
| `.github/workflows/` | CI on push and pull request to `main` |
| `data/` | Mock data: `Air_Freight_RFP_Mock_Data.xlsx` (Shipper RFP + Transit Table) |

## How route planning works

From a transit-table upload to the route chosen for each lane. There are four stages:

1. A transit table is imported, and its flights go into an in-memory graph.
2. An RFP arrives, and each lane's required services are worked out.
3. Every possible route is found and checked against the lane's needs.
4. A person reviews and approves the routes.

Only stage 2 uses the LLM to read services, and only on the RFP side. The services a flight offers are always read with fixed rules. Routing itself is deterministic: the same graph, lane, and settings always give the same routes.

### Special services

There are six fixed services (`models/domain/enums.py`):
- `STANDARD_GENERAL_CARGO`
- `FRAGILE_HANDLING`
- `DANGEROUS_GOODS`
- `HIGH_VALUE_SECURITY`
- `OVERSIZED_CARGO`
- `TEMPERATURE_CONTROLLED_2_8C`

Flights and lanes are both reduced to this list, so matching a lane to a flight is an exact comparison. Standard general cargo is the baseline: every flight is assumed to carry it, so it never blocks a route.

### Stage 1: Import the transit table

Code: `ai_workflows/tools/imports/` and `ai_workflows/tools/routing/transit.py`.

1. **Upload.** On the Imports page, choose *Transit table* and upload a CSV or Excel file. For a workbook with several sheets, you pick the sheet.
2. **Column mapping:** which column is origin, destination, transit days, and services.
   - **Rules first** (`mapping.py`). Each header is normalised (lower case, filler words such as "airport" or "days" removed) and compared with the known names for each field.
   - **LLM for the rest** (`service.py`, `map_sheet`). Headers the rules can't match are sent to Claude in one call, with up to five sample values from each column. Claude returns a field (or none), a confidence, and a reason for each header.
   - **Review when unsure.** The import waits on the Imports page for a person to confirm the mapping when:
     - an LLM mapping is below the confidence threshold (`TRIAGE_MIN_CONFIDENCE`, default 0.85), or
     - a required field has no column.
   - The LLM only matches **headers**. It never decides which services a flight offers.
3. **Row validation** (`validate.py`). Each row is checked.
   - The services cell is split on `,` `;` `|` `/` or new lines.
   - Each name is matched to the fixed list with patterns (`services.py`). For example, "hazmat" or "DG" becomes dangerous goods, and "reefer" or "2-8C" becomes temperature controlled.
   - A row with a service name not on the list is rejected and reported with its row number. Rows are never dropped silently.
4. **Load into the graph** (`load_transit_table`).
   - The valid rows are saved as `flight` rows, and the upload's flights are added to the in-memory graph.
   - The graph is a map from each airport to the flights leaving it.
   - Routing only ever reads this graph, never the flights table. The graph is rebuilt from the database when the backend starts.
5. **Several tables at once** (`tools/routing/graph.py`).
   - Every valid upload is in the graph. For the same origin→destination pair, only the **newest** upload's flights are used.
   - In **Settings → Transit tables** you can invalidate an upload: its flights leave the graph, and older flights for those pairs come back. Re-validating adds it again.
   - Routes already chosen don't change. New RFPs and re-plans use the updated graph.
   - If an RFP reached routing while no valid table was loaded, it pauses at a *Transit table required* checkpoint and continues when one is loaded.

### Stage 2: Work out what each lane needs

Code: `ai_workflows/nodes/parse_requirements.py` and `ai_workflows/tools/requirements/keywords.py`.

Each lane of an RFP has an origin, a destination, a maximum transit time in days, and the shipper's free-text note, such as *"please arrange dangerous-goods handling on every leg"*.

1. **LLM extraction.** Lanes are sent to Claude in batches of 20. For each lane, Claude returns:
   - the required services, from the fixed list,
   - notes,
   - a confidence, and
   - any ambiguous phrases.
2. **Keyword cross-check.** Fixed patterns run on the same note. They give their own answer only when every request in the note matches a known phrase and nothing is negated or hedged ("no special handling", "maybe fragile").
3. **Requirement confirmation checkpoint.** A person confirms a lane's services on the RFP page when:
   - Claude's confidence is below the threshold,
   - Claude flags an ambiguous phrase,
   - Claude returns nothing for the lane, or
   - the keyword rules and Claude disagree.

   Nothing is guessed.

When this stage is done, each lane has a confirmed list of required services.

### Stage 3: Find and check every route

Code: `ai_workflows/tools/routing/engine.py` (`route_lane`), called for each lane by `ai_workflows/nodes/plan_routes.py`.

Settings → Routing controls two things:
- **Max legs:** default 2, between 1 and 4.
- **Route priority:** *fewest legs, then shortest time*, or *shortest time, then fewest legs*.

For each lane:

1. **Find all paths** (`enumerate_paths`). A search outward from the origin keeps every path that:
   - reaches the destination,
   - never visits the same airport twice, and
   - has at most *max legs* flights.
2. **Check each path** (`evaluate_path`).
   - **Time:** the transit days of its legs are added up and compared with the lane's maximum.
   - **Services:** a service counts as met only if **every leg** offers it. One leg without dangerous-goods handling means the path fails dangerous goods. So "including on connecting flights" is always enforced.
   - A path is **feasible** when it arrives within the maximum and no required service is unmet.
3. **Rank and choose.**
   - All paths are sorted by the route priority, with the path text as a final tie-break so results are repeatable.
   - The first **feasible** path is selected.
   - Every path, feasible or not, is saved as a `route` row, so a person can switch to another one later.
4. **When nothing is feasible.** The lane is marked infeasible, with one of three reasons:
   - no path exists within the leg limit,
   - every path is too slow (with the fastest time given), or
   - paths arrive in time but miss a service (with the missing services named).

   The 3 **nearest misses** are kept: fewest missing services first, then fewest days over the limit, then the route priority.

Each lane's result, and the rule that produced it, is written to the agent orchestration log and to Langfuse.

Example from the mock data, with max legs 2:

| Lane | Needs | Result |
|---|---|---|
| MEX → CDG | Dangerous goods on every leg, ≤ 11 days | Direct flight with DG, 11 days → **routed** |
| DFW → MEX | High-value security on every leg, ≤ 17 days | DFW → YYZ → MEX, both legs with security, 15 days → **routed** |
| FRA → MEX | DG **and** oversized on every leg, ≤ 13 days | No path offers both on every leg in time → **infeasible** |

### Stage 4: People review the routes

1. **Lane override checkpoint (only if a lane is infeasible).** For each such lane, a person sees the reason and the nearest misses, then either:
   - accepts a near-miss route, knowingly missing a service or the deadline, or
   - declines the lane.

   Lanes left undecided are declined.
2. **Route plan approval (Checkpoint 1, always).** Every lane is shown with its chosen route, any unmet services, and any decline reasons. The reviewer can:
   - approve,
   - switch a lane to another saved route,
   - decline a lane,
   - **re-plan** after changing the routing settings, which runs stage 3 again, or
   - reject the RFP.

   **Auto mode** (Settings → Routing, off by default) skips this checkpoint when every lane was routed by the agent with every requested service and within its maximum transit time. The skip is logged as an `auto_approve` step. Auto mode skips nothing else: uncertain cases (low LLM confidence, a lane with no full route, an unclear price, a new shipper) and every email to the shipper still wait for a person.
3. **Pricing.** Only routed lanes continue. They get lane references (`RFP-XXXX-L01`, …) and pricing requests go to the pricing team. If no lane is routable, the RFP ends.
4. **Price checks.** A price per ton must be a number greater than 0.
   - **From the pricing team:** a 0 or negative price is kept for the audit trail, but marked *unclear* with the error. The lane then goes to pricing review.
   - **Typed by a person** at pricing review or quote approval: a bad value is refused. The API returns 422 naming the lane, and the form shows the error and blocks submitting.

## 1. Prerequisites

| Tool | Version | Install (macOS) |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | latest | `brew install uv`, or `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| Python | 3.12 (pinned in `.python-version`) | nothing to do: uv downloads it |
| Docker Desktop | recent | <https://www.docker.com/products/docker-desktop/> |
| Node.js | 22 (`frontend/.nvmrc`) | `brew install nvm`, then `nvm install 22` |
| Git | any | `xcode-select --install` |

You also need:
- Two Yahoo Mail accounts (step 4).
- An Anthropic API key (step 5).
- Optionally, a Langfuse Cloud project (step 5). Without one, traces are written to a rolling local log file.

## 2. Install

```bash
git clone <this repo> rfp-response-automation
cd rfp-response-automation

uv sync                                   # Python 3.12, all workspace packages, dev tools
(cd frontend && nvm use 22 && npm ci)     # frontend packages
uv run pre-commit install                 # run the linters automatically before each commit
cp .env.example .env                      # then fill it in (next step)
```

## 3. Configure `.env`

`.env` is gitignored; never commit it.

| Key | Value |
|---|---|
| `ANTHROPIC_API_KEY` | Your Anthropic API key (step 5) |
| `LLM_MODEL` | `claude-sonnet-5-5` by default |
| `LLM_EFFORT` | `medium` by default (`low` … `max`) |
| `TRIAGE_MIN_CONFIDENCE` | `0.85` by default. Below it, the LLM's answer goes to a person. |
| `APP_EMAIL`, `APP_EMAIL_PASSWORD` | The client's inbox: the app sends from and reads this account. The password is a Yahoo **app password**. |
| `PRICING_EMAIL`, `PRICING_EMAIL_PASSWORD` | The pricing team. The app sends pricing requests to this address. Only the simulator uses the password, to reply as the pricing team. |
| `DATABASE_URL` | `postgresql+psycopg://rfp:rfp@localhost:5432/rfp` (the Docker database) |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Optional, from Langfuse Cloud. Leave empty to trace to the local log file instead. |
| `LANGFUSE_HOST` (or `LANGFUSE_BASE_URL`) | `https://cloud.langfuse.com` (EU) or `https://us.cloud.langfuse.com` (US). It must match the region your keys were created in. |
| `LANGFUSE_PROJECT_ID` | Optional: lets the orchestration panel link each step to its trace |
| `TRACE_LOG_DIR`, `TRACE_LOG_MAX_MB`, `TRACE_LOG_BACKUPS` | Optional: where the local trace log goes when Langfuse is off (default `logs/`), the size at which it rotates (default 10 MB), and how many rotated files to keep (default 5) |
| `DEV_EMAIL_INJECTION` | `true` in development: lets the simulator inject inbound emails without a mailbox |
| `EMAIL_POLL_SECONDS` | How often the app inbox is read (default `30`) |

Shippers are **not** configured anywhere. The app discovers them from mail arriving in `APP_EMAIL`.

## 4. Email setup (Yahoo Mail)

The app uses two Yahoo Mail accounts: **app** (the client's inbox) and **pricing** (the pricing team). Yahoo doesn't let other apps sign in with your normal password, so each account needs an **app password**. Do these steps for both accounts:

1. **Create the account** at <https://login.yahoo.com/account/create>, for example `acme-rfp-app@yahoo.com`. Skip this if you're reusing one.
2. **Open Account security** at <https://login.yahoo.com/account/security>.
3. **Generate an app password.**
   1. Click **Generate app password** (sometimes labeled *Generate and manage app passwords*).
   2. Enter a name such as `rfp-app` and click **Generate password**.
   3. If Yahoo asks you to turn on 2-step verification first, do that, then come back.
4. **Copy the password.** It is 16 letters, and Yahoo shows it only once. Spaces are fine; the app removes them.
5. **Nothing else to switch on.** Yahoo Mail allows IMAP and SMTP access by default.
6. **Put the addresses and passwords in `.env`:**

   ```dotenv
   APP_EMAIL=acme-rfp-app@yahoo.com
   APP_EMAIL_PASSWORD=abcdefghijklmnop
   PRICING_EMAIL=acme-rfp-pricing@yahoo.com
   PRICING_EMAIL_PASSWORD=qrstuvwxyzabcdef
   ```

7. **Run the round-trip check.** The app account emails the pricing account, the pricing account replies, and the app reads the reply:

   ```bash
   uv run python -m scripts.simulator.roundtrip
   ```

   - It prints the mail servers picked for each address, then `PASSED` when the reply is threaded and carries the reference code.
   - It warns if a message landed in the spam folder. Yahoo shows this folder as **Spam**; over IMAP it is called `Bulk`. If that happens, open the account in Yahoo Mail, mark the message **Not spam**, and run the check again. New accounts often start out in spam.

The Yahoo servers are already set in `ai_workflows/integrations/email/config.py`:
- SMTP: `smtp.mail.yahoo.com`, port 465, SSL.
- IMAP: `imap.mail.yahoo.com`, port 993.

## 5. Anthropic and Langfuse

**Anthropic** (required for the AI steps):
1. Sign in at <https://console.anthropic.com>, open **API keys**, and create a key.
2. Put it in `ANTHROPIC_API_KEY`.

Without a key the app still runs, but every AI step goes to a person instead of being guessed.

**Langfuse Cloud** (optional tracing). If you skip this, the app runs normally and writes every trace to a rolling local log instead (see below).
1. Sign up at <https://cloud.langfuse.com> and create a project.
2. In **Project settings → API keys**, create a key pair.
3. Copy the keys into `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`.
4. Set `LANGFUSE_HOST` (or `LANGFUSE_BASE_URL`, the name Langfuse's own snippet uses) to your project's region. EU keys only work on `cloud.langfuse.com`, US keys only on `us.cloud.langfuse.com`.

On startup the backend checks the keys against that host. If the check fails (wrong keys, wrong region), the backend log and `GET /api/config` (`tracing_error`) give the reason. The app uses Langfuse SDK 5 (OpenTelemetry-based), which is required by Langfuse Cloud since its older ingestion API was retired.
5. Optional: copy the project ID from the project URL (`…/project/<id>/…`) into `LANGFUSE_PROJECT_ID`, so the UI can link to traces.

**Local trace log (when the Langfuse keys are empty).**
- Every trace, span, and LLM call is written as one JSON line to `logs/traces.log`.
- The file rotates at `TRACE_LOG_MAX_MB` (10 MB by default), keeping `traces.log.1` … `traces.log.5`.
- Each line has `ts`, `kind` (`trace`, `span`, `generation`, `trace_end`), `trace_id`, `session_id` (the RFP reference), `name`, and the step's input, output, and metadata.
- The trace ID is the same one shown on each step in the orchestration panel. To find one run:

  ```bash
  grep '"session_id": "RFP-7K2M"' logs/traces.log | jq .
  ```

- If Langfuse keys are set but Langfuse can't be reached, that run is written to the same file instead.
- The `logs/` folder is gitignored, and in Docker it is mounted from the repo.

## 6. Run the app

### Option A: local processes (recommended for development)

Use three terminals, each started at the repo root:

```bash
# 1. Database
docker compose up -d db

# 2. Backend API on http://localhost:8000 (interactive docs at /docs). Creates the tables on startup.
uv run uvicorn backend.app.main:app --reload

# 3. Frontend on http://localhost:5173
cd frontend && nvm use 22 && npm run dev
```

Open <http://localhost:5173>.
- The Vite dev server forwards `/api`, including WebSockets, to the backend on :8000. Set `BACKEND_URL` to point it elsewhere.
- The status bar at the bottom shows:
  - whether Claude is configured
  - the email poller's state (hover to see the provider)
  - the number of flights loaded
  - where traces go (`Tracing: Langfuse` or `Tracing: local log`; hover for the file)
  - the confidence threshold

### Option B: everything in Docker

```bash
docker compose up --build     # db, backend on :8000, UI on http://localhost:5173 (nginx)
```

The backend container reads the same `.env`. Its database URL is switched to the `db` container automatically.

### Stop and reset

```bash
docker compose down                                  # stop containers (data stays in a volume)
uv run python -m backend.app.manage reset-db         # delete ALL app data and recreate tables (no migrations yet)
```

## 7. First run walkthrough

1. **Load the transit table.**
   1. On **Imports**, upload `data/Air_Freight_RFP_Mock_Data.xlsx` as *Transit table (flights)*.
   2. Pick the *Transit Table* sheet, and confirm the column mapping if asked.

   Once mapped, the flights are added to the in-memory routing graph (the status bar shows the count). Routing waits until a transit table is loaded, and any RFP that was waiting continues. Later uploads are added to the earlier ones (for the same airport pair, the newest file wins). To stop using a file, invalidate it under **Settings → Transit tables**; you can re-validate it later.
2. **Start an RFP.** Use any one of these:
   - **Real email:** send the sample sheet as an attachment to `APP_EMAIL` from any mailbox you own. It appears within `EMAIL_POLL_SECONDS`.
   - **Simulator:** `uv run python -m scripts.simulator run shipper/new_rfp`
   - **Upload:** on **Imports**, upload an RFP sheet and click *Start an RFP from this file*.
3. **Work the checkpoints.** Wherever the run needs a person, the RFP page shows an amber **Needs you** card with the form for that step. The sidebar and status bar count everything waiting on you. In order, the steps are:
   - new sender review
   - column mapping
   - requirement confirmation
   - infeasible lanes
   - **Checkpoint 1** (route plan)
   - pricing review
   - **Checkpoint 2** (quote)
   - clarification or answer emails
   - kickoff approval
4. **Price the lanes.** After Checkpoint 1, the app emails the pricing team.
   - Reply from the pricing mailbox, or run `uv run python -m scripts.simulator run pricing/with_reference`.
   - For missing lanes, click **Send follow-up** or enter the prices by hand.
5. **Send the quote and get a decision.**
   1. Approve the quote at Checkpoint 2.
   2. Reply to the quote as the shipper: from the mailbox that sent the RFP, or with `uv run python -m scripts.simulator run shipper/accept`.

   On acceptance, the proposal is stored and a kickoff invite (`.ics`) is drafted for approval.
6. **Follow the RFP's progress.** The **Workflow progress** card at the top of each RFP page shows the run as stages (each with a coloured header and a status tag): Intake → Shipper review → Requirements → Route planning → Route approval → Pricing → Quote & send → Shipper decision → Kickoff.
   - Green is done, blue (pulsing) is running, amber **Needs you** is a blocker for a person, violet is waiting for an email reply, red is a failure, and grey means stopped or not reached.
   - Loops show as counters, such as `↻ 2 follow-ups` on Pricing.
   - Tick **Show full flowchart** for the branching graph of every node. It starts at the shipper's email, and the path the run took is drawn solid. Zoom and pan as needed.
   - Click **Intake** (or the flowchart's first box) to read the shipper's original email.
   - **Decisions so far**, near the bottom of the page, is a trail (o──o──o) of every decision made, ending in who decides next: you, the pricing team, the shipper, or the agent.
   - Click any stage (or flowchart node) to open its drawer: summary and timings, the error and a **Retry** button if it failed, the checkpoint form if it is waiting on you, and that stage's agent steps with their reasoning.
7. **Watch the agents.** The **Agent orchestration** panel on the right shows every step live: the source it used, its reasoning and evidence, and its confidence against the threshold. Click a lane to filter to it.
   - **⌄** collapses it to a thin bar at the bottom: the latest step, `⚑N` threads waiting for a person, and how long ago. Click the bar to expand it again. The choice is remembered.
   - **⤢** opens the full Orchestration page with more filters.
8. **Check the Inbox.** It shows every email with its label and reasoning. Label and link the *Needs review* emails by hand there.

Sending email needs the app mailbox (step 4). Without it, a run pauses with an error at its first outgoing email, and the UI warns you before you approve a step that sends email.

## 8. Simulator

The simulator plays the pricing team, shippers, and other senders (Design.md §8.8).
- Scenarios live in `scripts/simulator/scenarios/`. The pricing team's replies are in their own `pricing/` folder.
- The backend must be running, because reference codes and prices are filled in from its data.

```bash
uv run python -m scripts.simulator list                                  # all scenarios and suites
uv run python -m scripts.simulator run shipper/new_rfp                   # a new RFP from a test shipper
uv run python -m scripts.simulator run pricing/missing_lane              # latest RFP awaiting pricing
uv run python -m scripts.simulator run pricing/with_reference --rfp RFP-7K2M
uv run python -m scripts.simulator run shipper/accept                    # latest RFP awaiting the shipper
uv run python -m scripts.simulator run suites/several_rfps
uv run python -m scripts.simulator run other/rfp_spf_fail --via inject   # SPF failure can only be injected
uv run python -m scripts.simulator run pricing/unusual_unit --dry-run    # print, don't send
```

How each kind of scenario is sent:
- **Pricing scenarios:**
  - With `PRICING_EMAIL_PASSWORD` set, they are sent from the pricing mailbox (`--via email`, or the default `--via auto`). The app picks them up on its next poll.
  - Without the password, they are injected.
  - Either way, `PRICING_EMAIL` must be set, because pricing replies are only trusted from that address.
- **Shipper and other scenarios:**
  - They are always injected through the backend's dev-only `POST /dev/inject-email`, which needs `DEV_EMAIL_INJECTION=true`.
  - They have no mailbox in `.env`, because the app discovers shippers from its inbox.
  - A shipper reply is injected from the address the RFP came from, so it links to the proposal.
- **Testing a real shipper:** email an RFP sheet to the app inbox from any account you own, then reply to the quote from that same account.

**Adding a scenario:**
1. Copy a scenario file in the right folder.
2. Keep its layout:
   - header lines: `description`, `from`, `subject`, `needs`, and optionally `attachment`, `address`, `spf`/`dkim`/`dmarc`/`spam`
   - `attachment` options:
     - `rfp_sample rows=8,15,22` takes rows from the mock RFP sheet, as a range (`1-5`), a list, or both.
     - `rfp_custom preset=unclear_airports` builds lanes the mock data doesn't have (see `CUSTOM_RFPS` in `scripts/simulator/attachments.py`).
   - `address` options:
     - `unknown`: a new made-up sender.
     - `colleague`: another address at the test shipper's company domain.
   - a `---` line
   - the body

Placeholders such as `{{rfp_ref}}`, `{{proposal_ref}}`, `{{lane_prices}}`, and `{{lane_prices_missing_last}}` are filled in from the running app.

## 9. Tests, linting, and CI

```bash
uv run pytest                                   # Python tests (SQLite, fake Claude, fake mailbox; no network)
cd frontend && npm test                         # frontend unit tests
cd frontend && npm run build                    # type check + production build
```

**Linters run automatically before every commit**, through [pre-commit](https://pre-commit.com) (installed in step 2). They check staged files and fix what they can:

| Language | Tools |
|---|---|
| Python (`models/`, `ai_workflows/`, `backend/`, `scripts/`) | ruff (lint + format), mypy (types) |
| TypeScript / React (`frontend/`) | Prettier, ESLint (typescript-eslint, react-hooks), tsc |
| Everything | trailing whitespace, end of file, YAML/TOML/JSON syntax, merge markers, large files, private keys |

- If a hook fixes a file, the commit stops so you can review the change and stage it again.
- To run every hook by hand: `uv run pre-commit run --all-files`.
- The frontend hooks need Node 22. If your default Node is older, they switch to 22 through nvm.

**CI** (`.github/workflows/ci.yml`) runs on every push and pull request to `main`, in three jobs:
1. the pre-commit hooks on all files
2. the Python tests
3. the frontend type check, lint, format check, tests, and build

## 10. Switching email provider

There is no provider setting: the app picks each account's mail servers from its email address. Provider details live in one file, `ai_workflows/integrations/email/config.py`, and the rest of the app uses plain SMTP and IMAP.

| Address domain | Servers used |
|---|---|
| `yahoo.*`, `ymail.com`, `rocketmail.com` | Yahoo Mail |
| `gmail.com`, `googlemail.com` | Gmail |
| `aol.*` | AOL Mail |
| `icloud.com`, `me.com`, `mac.com` | iCloud Mail |
| `zoho.com`, `zohomail.com` | Zoho Mail |
| `fastmail.com`, `fastmail.fm` | Fastmail |

To switch provider:
1. Put the new accounts' addresses and app passwords in `APP_EMAIL`, `APP_EMAIL_PASSWORD`, `PRICING_EMAIL`, and `PRICING_EMAIL_PASSWORD`. The two accounts may even be on different providers.
2. Restart the backend.
3. Run `uv run python -m scripts.simulator.roundtrip`.

For any other domain, such as a company domain, add the servers to `.env`:

```dotenv
EMAIL_SMTP_HOST=smtp.example.com
EMAIL_SMTP_PORT=465
EMAIL_SMTP_SECURITY=ssl        # ssl (usually port 465) or starttls (usually port 587)
EMAIL_IMAP_HOST=imap.example.com
EMAIL_IMAP_PORT=993
# EMAIL_SPAM_FOLDER=Junk       # optional; normally found from the server's \Junk folder flag
```

- When set, these values apply to both accounts and win over the preset. For example, `EMAIL_SMTP_PORT=587` with `EMAIL_SMTP_SECURITY=starttls` changes how Yahoo mail is sent.
- To support a new domain permanently, add it to `PRESETS` and `DOMAINS` (or `FIRST_LABELS`) in `config.py`.
- Providers that allow only OAuth logins, such as Outlook.com and Microsoft 365, would need a token flow that isn't built yet (Design.md §8.9).

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| `Yahoo Mail rejected the login` | Use an **app password**, not your normal password. Generate a new one if it was revoked. |
| Status bar shows `Email poller: disabled` | `APP_EMAIL` or `APP_EMAIL_PASSWORD` is empty, or its domain has no preset and no `EMAIL_SMTP_HOST`/`EMAIL_IMAP_HOST` (hover for the reason). Fix `.env`, then restart the backend. |
| Status bar shows `Email poller: stopped` | The mail server refused the connection. The red step in the orchestration panel has the message. Fix the cause, then restart the backend. |
| A run stopped at a step that sends email | The app mailbox isn't configured, or sending failed. Fix it, then click **Retry** on the RFP page. |
| Emails land in spam | Common for new accounts. Mark them **Not spam** in Yahoo Mail; the round-trip check reports it. |
| Every AI step goes to a person | `ANTHROPIC_API_KEY` is missing or invalid; the status bar says `No ANTHROPIC_API_KEY`. |
| Database errors such as `relation … does not exist` after pulling | `uv run python -m backend.app.manage reset-db` |
| No traces in Langfuse | The keys were refused (usually a region mismatch: keys made on `us.cloud.langfuse.com` need `LANGFUSE_HOST=https://us.cloud.langfuse.com`) or are empty. `GET /api/config` shows `tracing` and `tracing_error`, and the backend log says why. Traces then go to `logs/traces.log`; nothing else is affected. |
| ESLint crashes in the commit hook | Node is older than 22: run `nvm install 22`. |
| Simulator says `Can't reach the backend` | Start the backend first (section 6). |

## License

AirQuote is licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE.md).

- You may use, copy, and change it for noncommercial purposes: personal use, study, research, and use by charities, schools, and public bodies.
- **Commercial use is not permitted.** For a commercial license, contact the owner, arpniksingh.
