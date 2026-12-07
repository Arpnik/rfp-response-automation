# Sample files and test walkthrough

Sample RFPs, shipper requests, price replies, and shipper replies for testing every workflow by hand.
All of them use the same 7 lanes, chosen so each routing outcome appears once.

## The files

| File | What it is | Used for |
|---|---|---|
| `rfp_with_requirements.xlsx` | Lane table **with** a requirements column (like the mock data) | Baseline RFP |
| `rfp_lanes_only.xlsx`, `.csv` | Lane table **without** requirements | RFP + separate written request |
| `shipper_request.txt`, `.docx`, `.pdf` | The shipper's written request: requirements per lane, as prose | Attach with `rfp_lanes_only.xlsx`, or paste into the UI upload |
| `rfp_table.docx`, `rfp_table.pdf` | The whole RFP as a **table inside a Word / PDF document** | RFP from a document |
| `rfp_multi_leg_email.txt` + `rfp_multi_leg.pdf` | 8 lanes split three ways: 2 in the **email body**, 4 in the PDF's **table**, 2 in the PDF's **free text**. Routes need 1 to 5 legs | Mixed formats and multi-leg routing (see below) |
| `rfp_letter.txt` | The whole RFP as a **letter with no table** (cities, kg, "nine days at most") | Claude reads the lanes |
| `pricing_reply_template.txt`, `.csv` | Pricing-team reply as text / CSV; replace `{RFP_REF}` with your RFP's code | Sending prices from a real mailbox |
| `shipper_replies/*.txt` | Shipper replies: accept (reference typed as `PRP - XXXX`), reject, question, conditional, unclear | Shipper decision |
| `send.py` | Sends any of the above into the running app, filling in the real references | Testing without mailboxes |

### Expected results for the 7 lanes (mock transit table, max legs 2)

| Lane | Needs | Expected |
|---|---|---|
| L01 MEX → CDG, ≤ 11 d | Dangerous goods | **Routed** direct, 11 days |
| L02 DFW → MEX, ≤ 17 d | High-value security | **Routed** DFW → YYZ → MEX, 15 days (no direct flight) |
| L03 NRT → GRU, ≤ 9 d | Dangerous goods | **Routed** NRT → BOG → GRU, 8 days |
| L04 FRA → MEX, ≤ 13 d | DG + oversized | **Infeasible:** no route offers both services |
| L05 FAI → SIN, ≤ 20 d | None | **Infeasible:** no route within 2 legs |
| L06 HKG → LAX, ≤ 11 d | 2–8 °C | **Infeasible:** fastest route takes 18 days |
| L07 DXB → MIA, ≤ 9 d | *"keep cool if possible, handle with care"* | **Needs you:** vague wording. Confirm *Fragile* → routed direct (3 days); confirm *2–8 °C* → infeasible |

### Expected results for the multi-leg RFP (`send.py rfp multi-leg`)

The selected route at each **max legs** setting (Settings → routing). Default priority: fewest legs, then shortest transit.

| Lane | Where | Needs | Max legs 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| 1 ATL → MEX, 8.5 t, ≤ 5 d | email body | Fragile | ATL → MEX, 3 d (**1 leg**) | same | same | same |
| 2 AMS → MEX, 22 t, ≤ 12 d | email body | None | AMS → YYZ → MEX, 10 d (**2 legs**, no direct flight) | same | same | same |
| 3 AMS → DXB, 14.2 t, ≤ 15 d | PDF table | Dangerous goods | AMS → DXB, 13 d (**1 leg**) | same | same | same |
| 4 ATL → BOG, 31 t, ≤ 14 d | PDF table | Fragile | ATL → ORD → BOG, 11 d (**2 legs**: the direct flight has no fragile handling) | same | same | same |
| 5 AMS → NRT, 9.8 t, ≤ 16 d | PDF table | 2–8 °C | infeasible | AMS → FRA → HKG → NRT, 14 d (**3 legs**) | same | same |
| 6 ATL → HKG, 40 t, ≤ 15 d | PDF table | None | infeasible | ATL → MEX → LHR → HKG, 12 d (**3 legs**) | same | same |
| 7 AMS → DFW, 12 t, ≤ 18 d | PDF text | 2–8 °C | infeasible | infeasible | AMS → FRA → HKG → NRT → DFW, 16 d (**4 legs**) | same |
| 8 ATL → DXB, 6.5 t, ≤ 35 d | PDF text | Fragile | infeasible | infeasible | infeasible | ATL → ORD → JFK → NRT → HKG → DXB, 31 d (**5 legs**) |

Set **max legs to 5** before sending to see every lane routed. To send it from a real mailbox instead, paste `rfp_multi_leg_email.txt` (without its `Subject:` line) as the body and attach `rfp_multi_leg.pdf`.

> **What happens:** the PDF table gives lanes 3–6. Claude then reads the email and PDF text and finds lanes 1, 2, 7 and 8, which aren't in the table. The RFP waits at **Lanes found outside the table: check them** (Imports page), with all 8 listed and the extra ones marked *from text*. Confirm them and the run goes on with 8 lanes.

## Two ways to send the emails

- **Real email:** send the email with the files attached:
  - an RFP to `APP_EMAIL`, from a mailbox you own;
  - prices from `PRICING_EMAIL`;
  - shipper replies from the mailbox that sent the RFP.

  The app picks them up within `EMAIL_POLL_SECONDS`.
- **`send.py`, no mailbox needed:** injects the email straight into the app. It needs `DEV_EMAIL_INJECTION=true` and the backend running. It fills in the real RFP / lane / proposal codes and saves each email under `data/samples/out/`.

  ```bash
  uv run python data/samples/send.py --help
  ```

  Below, `send.py …` is short for `uv run python data/samples/send.py …`, run from the repo root.

  > The app **really sends** its own emails (pricing request, quote, invite). An injected RFP comes from `maya.chen@acme-freight.example` (undeliverable) unless you pass `--from you@yourmail.com`. Use your own address to receive the quote.

## Step by step

### 0. Start

1. Start the app (`docker compose up -d --build`, or section 6 of the main README) and open <http://localhost:5173>.
2. **Imports** → upload `data/Air_Freight_RFP_Mock_Data.xlsx` as *Transit table* → pick the *Transit Table* sheet. The status bar shows **100 flights**.

### 1. Send an RFP (pick one way)

| Way | Real email / UI | Or run |
|---|---|---|
| A. Table with requirements column | Email `rfp_with_requirements.xlsx` | `send.py rfp column` |
| B. Lanes + separate written request | Email `rfp_lanes_only.xlsx` **and** `shipper_request.txt` (or `.docx`, `.pdf`) | `send.py rfp txt` (or `docx`, `pdf`) |
| C. RFP as a table in a document | Email `rfp_table.docx` or `rfp_table.pdf` | `send.py rfp table-docx` (or `table-pdf`) |
| E. No table at all: Claude reads the lanes | Email `rfp_letter.txt` (or paste it as the body) | `send.py rfp letter` (body) or `letter-file` (attached) |
| F. Nothing readable | Email *"Can you send rates for some shipments out of Asia?"* | `send.py rfp vague`. Triage may hold it: label it **RFP** in the Inbox |
| D. UI upload + pasted request | **Imports** → upload `rfp_lanes_only.csv` (or `rfp_table.docx` / `.pdf`) as *RFP lanes* → *Start an RFP from this file* → paste `shipper_request.txt` into **Shipper's request** | — |

Add `--from you@yourmail.com` to any `send.py rfp …`. The new RFP shows on **RFPs** (note its code, e.g. `RFP-T55G`).

**E / F, no table:** the RFP first waits at **Check the lanes Claude read** (Imports page, linked from the RFP). The email text sits above an editable lane table; blank or invalid cells are outlined red. Fix them, add or remove lanes, then **Confirm lanes**.
- For F, Claude says it can't read any lanes, gives the reason, and the table starts with one blank lane.
- In **auto mode** (Settings → auto-approve route plan), the lanes are used without this step, but only if Claude's confidence is at least the threshold (0.85) and every lane is complete.
- `shipper_request.txt` uploaded alone as *RFP lanes* shows the partial case: 7 routes are read, but tons and days are blank for you to fill in.

### 2. Work the checkpoints

Open the RFP. Each step shows an amber **Needs you** card:

1. **New sender review** → *Approve* (name: Acme Freight).
2. **Requirement confirmation:** only **L07** is flagged, with the vague phrase. Pick **Fragile handling** → *Confirm*.
3. **Infeasible lanes:** L04, L05, and L06, each with its reason and nearest misses → *Decline* all three.
4. **Checkpoint 1 (route plan):** L01, L02, L03, and L07 routed as in the table above → *Approve*. The app emails the pricing team.

### 3. Send prices (pick one or more)

| Case | Run | Expected |
|---|---|---|
| All lanes | `send.py pricing RFP-XXXX full` | All 4 priced → Checkpoint 2 |
| One missing | `send.py pricing RFP-XXXX missing` | 3 priced, L07 missing; **Send follow-up** or **Enter prices myself** |
| No lane codes | `send.py pricing RFP-XXXX no-ref` | Matched to lanes by airports |
| Invalid prices | `send.py pricing RFP-XXXX invalid` | 0 and per-kg prices marked *unclear* → **Pricing review** (a price must be > 0 per ton) |
| CSV attached | `send.py pricing RFP-XXXX sheet` | Read as a table, no AI |
| Table in Word / PDF | `send.py pricing RFP-XXXX table-docx` (or `table-pdf`) | Read as a table, no AI |
| Prices in a letter (no table, no codes) | `send.py pricing RFP-XXXX letter` | Claude reads the attached letter and matches lanes by airports |
| Unreadable reply | `send.py pricing RFP-XXXX garbled` | Claude says it can't read it → **Pricing review** with the reason; enter the prices yourself |
| In-app button | **🧪 Simulate pricing reply** on the *Waiting for the pricing team* card | All open lanes priced |
| Real email | From `PRICING_EMAIL`: reply to the pricing request with `pricing_reply_template.txt` (replace `{RFP_REF}`), or attach `pricing_reply_template.csv` | As *All lanes* |

Send the cases in the order you like: the latest price per lane wins.

### 4. Approve the quote (Checkpoint 2)

- The table shows each lane's route, services, and price next to the drafted email.
- A **red box** appears only if the draft text doesn't match those facts (lane code, route, price, or an unmet service missing).
- The quote must list all 7 lanes: L04–L06 as declined, with reasons → *Approve*.

### 5. The shipper's decision (pick one)

| Case | Run (or send from the RFP's mailbox) | Expected |
|---|---|---|
| Accept, reference typed `PRP - XXXX` | `send.py shipper RFP-XXXX accept` | Accepted with reason → **Kickoff approval** for Thursday 15:00 UTC |
| Reject with a reason | `send.py shipper RFP-XXXX reject` | Rejected, reason stored; flowchart ends **✕ Rejected by …** |
| Question | `send.py shipper RFP-XXXX question` | An answer email waits for your approval |
| Conditional | `send.py shipper RFP-XXXX conditional` | Treated as unclear → clarification email for approval |
| Unclear, no reference | `send.py shipper RFP-XXXX unclear` | Clarification email for approval. Try **Skip**, then **↻ Reprocess email** on that reply (Inbox) |

### 6. Check the result

- **RFP page → Proposal:** 4 quoted lanes with route and price, plus 3 **Declined: …** rows with their reasons. Kickoff time is shown.
- **Workflow progress → Show full flowchart:** ends in **✓ Accepted by …** (or the rejection) with the reason.
- **Agent orchestration** panel: every step, with source, reasoning, and confidence.
- **Database** (optional):

  ```bash
  docker compose exec db psql -U rfp -d rfp -c "select * from proposal_lane"
  ```

### Start over

Run any step 1 option again for a fresh RFP, or wipe everything with `uv run python -m backend.app.manage reset-db`.
