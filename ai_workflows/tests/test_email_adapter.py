from ai_workflows.integrations.email.client import build_message
from ai_workflows.integrations.email.reader import parse_auth_results, parse_message
from models.domain.email import AttachmentData, OutboundEmail


def test_build_and_parse_roundtrip():
    out = OutboundEmail(
        to="pricing@example.com",
        subject="[RFP-7Q2K-L03] Pricing request",
        body="Hello\n\nReference: RFP-7Q2K-L03",
        in_reply_to="<abc@x>",
        reference_headers={"X-RFP-Ref": "RFP-7Q2K-L03"},
        attachments=[AttachmentData(file_name="lanes.csv", content_type="text/csv", content=b"a,b\n1,2\n")],
    )
    msg = build_message("app@example.com", out, "RFP Team")
    raw = msg.as_bytes()
    raw = b"Authentication-Results: mx.google.com; spf=pass smtp.mailfrom=x; dkim=fail; dmarc=pass\r\n" + raw
    inbound = parse_message(raw)
    assert inbound.message_id == msg["Message-ID"]
    assert inbound.from_address == "app@example.com" and inbound.from_name == "RFP Team"
    assert inbound.in_reply_to == "<abc@x>" and "<abc@x>" in inbound.references
    assert inbound.raw_headers["X-RFP-Ref"] == "RFP-7Q2K-L03"
    assert "Reference: RFP-7Q2K-L03" in inbound.body_text
    assert inbound.attachments[0].file_name == "lanes.csv" and inbound.attachments[0].content == b"a,b\n1,2\n"
    assert (inbound.spf, inbound.dkim, inbound.dmarc) == ("pass", "fail", "pass")


def test_missing_auth_results():
    assert parse_auth_results(None) == {"spf": "missing", "dkim": "missing", "dmarc": "missing"}


def _alternative(plain: str, html: str) -> bytes:
    from email.message import EmailMessage

    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = "p@x.test", "r@x.test", "Re: prices", "<a@x.test>"
    m.set_content(plain)
    m.add_alternative(html, subtype="html")
    return bytes(m)


def test_a_table_in_the_body_is_read_from_the_html_one_row_per_line():
    # Gmail's plain-text copy of a table is one run of words; the HTML keeps the cells (a real reply).
    plain = (
        "Lane reference Origin Destination Price / ton (USD)\r\nRFP-F623-L01 ATL MEX 10 AMS → YYZ →\r\n"
        "MEX 22.0 General cargo 100 per ton.\r\n"
    )
    html = (
        "<style>td{color:red}</style><div dir=ltr><table><thead><tr><th>Lane reference</th><th>Origin</th>"
        "<th>Destination</th><th>Price / ton (USD)</th></tr></thead><tbody><tr><td>RFP-F623-L01</td>"
        "<td>ATL</td><td>MEX</td><td>10</td></tr></tbody></table> AMS → YYZ → MEX 22.0 General cargo "
        "100 per ton.<br><br><div>On Mon, <a href='mailto:r@x.test'>r@x.test</a> wrote:</div>"
        "<blockquote><div>Hello Pricing team,</div><div><br></div><table><tr><td>RFP-F623-L02</td>"
        "<td>AMS</td><td></td></tr></table></blockquote></div>"
    )
    lines = parse_message(_alternative(plain, html)).body_text.splitlines()
    assert lines[:3] == [
        "Lane reference | Origin | Destination | Price / ton (USD)",
        "RFP-F623-L01 | ATL | MEX | 10",
        "AMS → YYZ → MEX 22.0 General cargo 100 per ton.",
    ]
    assert "On Mon, r@x.test wrote:" in lines  # the address isn't repeated
    assert "> RFP-F623-L02 | AMS |" in lines  # the quoted request stays marked as quoted
    assert not any("color" in ln for ln in lines)  # style blocks are not text


def test_a_body_without_a_table_keeps_the_authors_plain_text():
    e = parse_message(_alternative("Rates follow tomorrow.\n\n-- Pricing", "<p>Rates follow <b>tomorrow</b>.</p>"))
    assert e.body_text == "Rates follow tomorrow.\n\n-- Pricing"
