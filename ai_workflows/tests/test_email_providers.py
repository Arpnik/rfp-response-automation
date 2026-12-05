"""Provider switching is configuration only (design §8.9): presets, overrides, SSL vs STARTTLS, spam folder."""

import smtplib
from typing import ClassVar

import pytest

from ai_workflows.integrations.email import client
from ai_workflows.integrations.email.config import PRESETS, EmailConfigError, mail_server
from ai_workflows.integrations.email.reader import find_spam_folder
from models.config.settings import EnvSettings
from models.domain.email import OutboundEmail


def settings(**kw) -> EnvSettings:
    return EnvSettings(_env_file=None, **kw)  # type: ignore[call-arg]


def test_yahoo_is_the_default():
    srv = mail_server(settings())
    assert srv == PRESETS["yahoo"]
    assert (srv.smtp_host, srv.smtp_port, srv.smtp_security) == ("smtp.mail.yahoo.com", 465, "ssl")
    assert (srv.imap_host, srv.imap_port) == ("imap.mail.yahoo.com", 993)


def test_switching_provider_is_one_setting():
    srv = mail_server(settings(email_provider="Gmail"))
    assert (srv.smtp_host, srv.smtp_port, srv.smtp_security) == ("smtp.gmail.com", 587, "starttls")
    assert srv.spam_folder == "[Gmail]/Spam"


def test_overrides_win_and_blank_ports_mean_preset():
    srv = mail_server(
        settings(email_smtp_port="", email_imap_host="imap.other.example", email_smtp_security="starttls")
    )
    assert srv.smtp_port == 465 and srv.imap_host == "imap.other.example" and srv.smtp_security == "starttls"


def test_custom_provider_needs_hosts():
    with pytest.raises(EmailConfigError, match="EMAIL_SMTP_HOST"):
        mail_server(settings(email_provider="custom"))
    srv = mail_server(
        settings(email_provider="custom", email_smtp_host="smtp.x.example", email_imap_host="imap.x.example")
    )
    assert (srv.smtp_host, srv.smtp_port, srv.smtp_security, srv.imap_port) == ("smtp.x.example", 587, "starttls", 993)


def test_bad_security_value_is_rejected():
    with pytest.raises(EmailConfigError, match="ssl"):
        mail_server(settings(email_smtp_security="tls"))


class _FakeSmtp:
    calls: ClassVar[list[str]] = []

    def __init__(self, host, port, timeout=None):
        self.calls.append(f"{type(self).__name__}:{host}:{port}")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        self.calls.append("starttls")

    def login(self, user, pw):
        self.calls.append(f"login:{user}:{pw}")

    def send_message(self, msg):
        self.calls.append("sent")


class SSL(_FakeSmtp):
    pass


class Plain(_FakeSmtp):
    pass


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ("yahoo", ["SSL:smtp.mail.yahoo.com:465", "login:app@yahoo.com:abcdefgh", "sent"]),
        ("gmail", ["Plain:smtp.gmail.com:587", "starttls", "login:app@yahoo.com:abcdefgh", "sent"]),
    ],
)
def test_sender_uses_ssl_or_starttls_from_the_preset(monkeypatch, provider, expected):
    _FakeSmtp.calls = []
    monkeypatch.setattr(smtplib, "SMTP_SSL", SSL)
    monkeypatch.setattr(smtplib, "SMTP", Plain)
    sender = client.SmtpSender("app@yahoo.com", "abcd efgh", "RFP", mail_server(settings(email_provider=provider)))
    mid, _ = sender.send(OutboundEmail(to="p@yahoo.com", subject="s", body="b"))
    assert _FakeSmtp.calls == expected and mid.endswith("@yahoo.com>")


def test_spam_folder_detection():
    yahoo = [
        b'(\\HasNoChildren) "/" "Inbox"',
        b'(\\HasNoChildren \\Junk) "/" "Bulk"',
        b'(\\HasNoChildren \\Sent) "/" "Sent"',
    ]
    assert find_spam_folder(yahoo) == "Bulk"
    no_flags = [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren) "/" "Junk"']
    assert find_spam_folder(no_flags) == "Junk"
    assert find_spam_folder(no_flags, preferred="Junk") == "Junk"
    assert find_spam_folder(no_flags, preferred="Nope") is None
    assert find_spam_folder([b'(\\HasNoChildren) "/" "INBOX"']) is None
