"""Provider switching is configuration only (design §8.9): presets, overrides, SSL vs STARTTLS, spam folder."""

import smtplib
from typing import ClassVar

import pytest

from ai_workflows.integrations.email import client
from ai_workflows.integrations.email.config import PRESETS, EmailConfigError, mail_server, provider_for
from ai_workflows.integrations.email.reader import find_spam_folder
from models.config.settings import EnvSettings
from models.domain.email import OutboundEmail


def settings(**kw) -> EnvSettings:
    return EnvSettings(_env_file=None, **kw)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("address", "key"),
    [
        ("app@yahoo.com", "yahoo"),
        ("App@Yahoo.co.uk", "yahoo"),
        ("x@ymail.com", "yahoo"),
        ("x@gmail.com", "gmail"),
        ("x@googlemail.com", "gmail"),
        ("x@aol.com", "aol"),
        ("x@icloud.com", "icloud"),
        ("x@me.com", "icloud"),
        ("x@zoho.com", "zoho"),
        ("x@fastmail.com", "fastmail"),
        ("x@acme-freight.com", None),
        ("", None),
    ],
)
def test_provider_comes_from_the_address(address, key):
    assert provider_for(address) == key


def test_yahoo_address_uses_yahoo_servers():
    srv = mail_server("app@yahoo.com", settings())
    assert srv == PRESETS["yahoo"]
    assert (srv.smtp_host, srv.smtp_port, srv.smtp_security) == ("smtp.mail.yahoo.com", 465, "ssl")
    assert (srv.imap_host, srv.imap_port) == ("imap.mail.yahoo.com", 993)


def test_switching_provider_is_just_a_new_address():
    srv = mail_server("app@gmail.com", settings())
    assert (srv.smtp_host, srv.smtp_port, srv.smtp_security) == ("smtp.gmail.com", 587, "starttls")
    assert srv.spam_folder == "[Gmail]/Spam"


def test_overrides_win_and_blank_ports_mean_preset():
    srv = mail_server(
        "app@yahoo.com",
        settings(email_smtp_port="", email_imap_host="imap.other.example", email_smtp_security="starttls"),
    )
    assert srv.smtp_port == 465 and srv.imap_host == "imap.other.example" and srv.smtp_security == "starttls"


def test_unknown_domain_needs_hosts():
    with pytest.raises(EmailConfigError, match="EMAIL_SMTP_HOST"):
        mail_server("rfp@acme-freight.com", settings())
    srv = mail_server(
        "rfp@acme-freight.com", settings(email_smtp_host="smtp.acme.example", email_imap_host="imap.acme.example")
    )
    assert (srv.smtp_host, srv.smtp_port, srv.smtp_security, srv.imap_port) == (
        "smtp.acme.example",
        587,
        "starttls",
        993,
    )


def test_bad_security_value_is_rejected():
    with pytest.raises(EmailConfigError, match="ssl"):
        mail_server("app@yahoo.com", settings(email_smtp_security="tls"))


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
    ("address", "expected"),
    [
        ("app@yahoo.com", ["SSL:smtp.mail.yahoo.com:465", "login:app@yahoo.com:abcdefgh", "sent"]),
        ("app@gmail.com", ["Plain:smtp.gmail.com:587", "starttls", "login:app@gmail.com:abcdefgh", "sent"]),
    ],
)
def test_sender_picks_servers_and_tls_from_its_address(monkeypatch, address, expected):
    _FakeSmtp.calls = []
    monkeypatch.setattr(smtplib, "SMTP_SSL", SSL)
    monkeypatch.setattr(smtplib, "SMTP", Plain)
    monkeypatch.setattr("ai_workflows.integrations.email.config.get_settings", settings)
    sender = client.SmtpSender(address, "abcd efgh", "RFP")
    mid, _ = sender.send(OutboundEmail(to="p@yahoo.com", subject="s", body="b"))
    assert _FakeSmtp.calls == expected and mid.endswith(address.split("@")[1] + ">")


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
