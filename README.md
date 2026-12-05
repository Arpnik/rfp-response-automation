# rfp-response-automation
An AI-assisted app that helps an air-freight client's RFP Response Team turn a shipper's Request for Proposal into a priced, routed quote, with humans approving key decisions and a live view of what the AI agents are doing.

See [Design.md](Design.md) for the full design.

## Repository layout

| Folder | What it holds |
|---|---|
| `frontend/` | React + TypeScript (Vite) UI |
| `backend/` | FastAPI app: REST, WebSocket, background email poller |
| `ai_workflows/` | LangGraph graph, LlamaIndex LLM calls, routing, imports, triage, email, simulator |
| `models/` | Every Pydantic / SQLModel model, shared by all of the above |
| `data/` | Mock data: `Air_Freight_RFP_Mock_Data.xlsx` (Shipper RFP + Transit Table) |

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (Python is pinned to 3.12 in `.python-version`)
- Docker Desktop (for PostgreSQL)
- Node 20+ (for the frontend)

## 1. Configure `.env`

```bash
cp .env.example .env   # already done if .env exists
```

Then fill in the values below. `.env` is gitignored; never commit it.

| Key | Value |
|---|---|
| `ANTHROPIC_API_KEY` | Your Anthropic API key (console.anthropic.com → API keys) |
| `LLM_MODEL` | `claude-sonnet-5-5` by default |
| `LLM_EFFORT` | `medium` by default (`low` … `max`) |
| `TRIAGE_MIN_CONFIDENCE` | `0.85` by default |
| `APP_EMAIL`, `APP_EMAIL_PASSWORD` | The client's inbox: the app sends from and reads this account |
| `PRICING_EMAIL`, `PRICING_EMAIL_PASSWORD` | The pricing team (played by the simulator) |
| `SHIPPER_EMAIL`, `SHIPPER_EMAIL_PASSWORD` | A test shipper (played by the simulator) |
| `OTHER_EMAIL`, `OTHER_EMAIL_PASSWORD` | Optional: marketing / unknown senders (simulator) |
| `DATABASE_URL` | `postgresql+psycopg://rfp:rfp@localhost:5432/rfp` for the Docker database |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | From Langfuse Cloud (see step 3). Leave empty to turn tracing off. |
| `LANGFUSE_HOST` | `https://cloud.langfuse.com` (or `https://us.cloud.langfuse.com` for a US project) |

## 2. Gmail setup (one-time, per account)

The app uses four free Gmail accounts: **app**, **pricing**, **shipper**, and optionally **other**. Each one needs an **app password**, a 16-character password that lets the app use SMTP and IMAP without your normal password. Repeat these steps for every account.

1. **Create the account.** Go to <https://accounts.google.com/signup> and create it, for example `acme-rfp-app@gmail.com`. Skip this if you're reusing an account.
2. **Turn on 2-Step Verification.** Open <https://myaccount.google.com/security>, go to **How you sign in to Google**, click **2-Step Verification**, and follow the prompts. App passwords are only offered once this is on.
3. **Create an app password.** Open <https://myaccount.google.com/apppasswords> (or search "App passwords" in your Google Account), enter a name such as `rfp-app`, and click **Create**.
4. **Copy the 16-character password** Google shows, for example `abcd efgh ijkl mnop`. It is shown only once. Spaces are fine; the app removes them.
5. **Check IMAP access.** IMAP is always on for personal Gmail accounts (Google removed the toggle in 2025). If you use a Google Workspace account, make sure your admin allows IMAP.
6. **Put the address and password in `.env`:**

   ```dotenv
   APP_EMAIL=acme-rfp-app@gmail.com
   APP_EMAIL_PASSWORD=abcd efgh ijkl mnop
   PRICING_EMAIL=acme-rfp-pricing@gmail.com
   PRICING_EMAIL_PASSWORD=qrst uvwx yzab cdef
   SHIPPER_EMAIL=acme-rfp-shipper@gmail.com
   SHIPPER_EMAIL_PASSWORD=...
   OTHER_EMAIL=acme-rfp-other@gmail.com      # optional
   OTHER_EMAIL_PASSWORD=...
   ```

7. **Run the round-trip check.** The app account sends a test request to the pricing account, the pricing account replies, and the app reads the reply:

   ```bash
   uv run python -m ai_workflows.simulator.roundtrip
   ```

   It prints `PASSED` when the reply is threaded and carries the reference code. If it warns that a message landed in **Spam**, open that account in Gmail, mark the message **Not spam**, and run the check again. New accounts often start out in spam.

**Troubleshooting**

- `Gmail rejected the login`: the app password is wrong or was revoked, or 2-Step Verification is off. Create a new app password.
- `App passwords` page says the setting isn't available: 2-Step Verification is off, or the account is a Workspace account whose admin has disabled it.
- Sending is slow or blocked: free accounts have daily limits. The demo sends a few hundred messages at most.

## 3. Langfuse Cloud (tracing)

1. Sign up at <https://cloud.langfuse.com> and create a project.
2. In **Project settings → API keys**, create a key pair.
3. Copy the public key and secret key into `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`. Set `LANGFUSE_HOST` to the region shown in the URL (EU: `https://cloud.langfuse.com`, US: `https://us.cloud.langfuse.com`).

## 4. Run

```bash
docker compose up -d db          # PostgreSQL
uv sync                          # Python packages for every workspace member
uv run pytest                    # tests
```

The backend, frontend, and simulator commands are added below as each part is built.
