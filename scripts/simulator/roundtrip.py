"""Email round-trip check (build plan step 1). Servers come from each account's address (Yahoo, Gmail, ...).

    uv run python -m scripts.simulator.roundtrip

1. The app account sends a test pricing request to the pricing account, with a reference code.
2. The pricing account finds it (INBOX or Spam) and replies, keeping the reference.
3. The app account finds the reply, matched by In-Reply-To and by the reference.
"""

import secrets
import sys
import time

from ai_workflows.integrations.email import config as cfg
from ai_workflows.integrations.email.client import SmtpSender
from ai_workflows.integrations.email.reader import ImapReader
from models.config.settings import get_settings
from models.domain.email import OutboundEmail

WAIT_SECONDS = 120


def _wait_for(reader: ImapReader, predicate, label: str):
    deadline = time.time() + WAIT_SECONDS
    while time.time() < deadline:
        for m in reader.fetch_new(since_days=1):
            if predicate(m):
                print(f"  found in {m.folder}: {m.subject!r} from {m.from_address}")
                if m.spam_verdict == "spam":
                    print(f"  WARNING: it landed in the spam folder ({m.folder}). Open webmail and mark it 'Not spam'.")
                return m
        print(f"  waiting for {label}...")
        time.sleep(10)
    return None


def main() -> int:
    s = get_settings()
    missing = [
        k for k in ("app_email", "app_email_password", "pricing_email", "pricing_email_password") if not getattr(s, k)
    ]
    if missing:
        print("Missing in .env: " + ", ".join(k.upper() for k in missing))
        return 2

    try:
        app_srv, pricing_srv = cfg.mail_server(s.app_email), cfg.mail_server(s.pricing_email)
    except cfg.EmailConfigError as e:
        print(e)
        return 2
    for who, srv in (("App", app_srv), ("Pricing", pricing_srv)):
        print(f"{who}: {srv.name} (SMTP {srv.smtp_host}:{srv.smtp_port} {srv.smtp_security}, IMAP {srv.imap_host})")

    ref = f"RFP-TEST-{secrets.token_hex(2).upper()}-L01"
    app_send = SmtpSender(s.app_email, s.app_email_password, "RFP Response Team", app_srv)
    pricing_send = SmtpSender(s.pricing_email, s.pricing_email_password, "Pricing Team", pricing_srv)
    pricing_read = ImapReader(s.pricing_email, s.pricing_email_password, include_spam=True, server=pricing_srv)
    app_read = ImapReader(s.app_email, s.app_email_password, include_spam=True, server=app_srv)

    print(f"1. App -> Pricing, reference {ref}")
    out_id, _ = app_send.send(
        OutboundEmail(
            to=s.pricing_email,
            subject=f"[{ref}] Round-trip test: pricing request",
            body=f"Please reply to this test.\n\nReference: {ref}",
            reference_headers={cfg.REFERENCE_HEADER: ref},
        )
    )
    print(f"  sent Message-ID {out_id}")

    print("2. Pricing reads and replies")
    req = _wait_for(pricing_read, lambda m: m.message_id == out_id, "pricing request")
    if not req:
        print("FAILED: pricing account never received the request.")
        return 1
    reply_id, _ = pricing_send.send(
        OutboundEmail(
            to=s.app_email,
            subject=f"Re: {req.subject}",
            body=f"Price: 1234 USD per ton.\n\nReference: {ref}",
            in_reply_to=out_id,
            references=[out_id],
        )
    )

    print("3. App reads the reply")
    reply = _wait_for(app_read, lambda m: m.message_id == reply_id, "pricing reply")
    if not reply:
        print("FAILED: app account never received the reply.")
        return 1
    ok_thread = reply.in_reply_to == out_id
    ok_ref = ref in reply.subject and ref in reply.body_text
    print(f"  threaded by In-Reply-To: {ok_thread}; reference in subject and body: {ok_ref}")
    print(f"  SPF={reply.spf} DKIM={reply.dkim} DMARC={reply.dmarc}")
    print("PASSED" if ok_thread and ok_ref else "FAILED")
    return 0 if ok_thread and ok_ref else 1


if __name__ == "__main__":
    sys.exit(main())
