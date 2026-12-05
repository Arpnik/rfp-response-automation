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
