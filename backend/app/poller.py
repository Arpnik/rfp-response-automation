"""Background email poller (design §8.3): every EMAIL_POLL_SECONDS, read the app inbox and process new mail.

If the mail server rejects the login or a limit is hit, the poller stops, the audit trail records the error,
and the reviewer sees it in the UI (§15).
"""

import logging
import threading

from ai_workflows.integrations.email.config import EmailConfigError, mail_server
from ai_workflows.integrations.email.inbox import poll_once
from ai_workflows.integrations.email.reader import EmailReadError, ImapReader
from ai_workflows.observability.steps import record_step
from backend.app.services import runtime
from models.config.settings import get_settings
from models.domain.enums import Actor, StepStatus

log = logging.getLogger(__name__)


class Poller:
    def __init__(self) -> None:
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.state = "stopped"
        self.last_error: str | None = None
        self.last_poll: str | None = None

    def start(self) -> None:
        s = get_settings()
        if not s.email_poller_enabled:
            self.state = "disabled (EMAIL_POLLER_ENABLED=false)"
            return
        if not (s.app_email and s.app_email_password):
            self.state = "disabled (APP_EMAIL / APP_EMAIL_PASSWORD not set)"
            return
        try:
            mail_server(s.app_email)
        except EmailConfigError as e:
            self.state, self.last_error = "disabled (email provider settings)", str(e)
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, name="email-poller", daemon=True)
        self.thread.start()
        self.state = "running"

    def stop(self) -> None:
        self.stop_event.set()

    def _loop(self) -> None:
        from datetime import UTC, datetime

        s = get_settings()
        reader = ImapReader(s.app_email, s.app_email_password)
        while not self.stop_event.is_set():
            try:
                n = poll_once(reader, runtime.runner())
                self.last_poll = datetime.now(UTC).isoformat()
                if n:
                    log.info("poller: %d new email(s)", n)
            except EmailReadError as e:
                self.state, self.last_error = "stopped (error)", str(e)
                record_step(
                    "poller",
                    "stopped",
                    actor=Actor.SYSTEM,
                    status=StepStatus.ERROR,
                    thread_ref="inbox",
                    source_ref=f"imap:{s.app_email}",
                    reasoning=f"The mail server rejected the connection, so polling stopped. Fix .env and restart: {e}",
                )
                return
            except Exception as e:  # keep polling; record the problem
                self.last_error = str(e)
                log.exception("poll failed")
            self.stop_event.wait(s.email_poll_seconds)


poller = Poller()
