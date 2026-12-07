from email import message_from_bytes, policy

from ai_workflows.integrations.email.client import build_message
from ai_workflows.integrations.email.templates import (
    email_document,
    html_to_text,
    sanitize_html,
    table_html,
    text_to_html,
)
from ai_workflows.nodes._pricing import pricing_email_html
from ai_workflows.nodes._proposal import quote_fact_problems, quote_html
from ai_workflows.tools.imports.filenames import safe_file_name
from models.domain.email import OutboundEmail

FACTS = [
    {
        "lane_reference": "RFP-T-L01",
        "origin": "FRA",
        "destination": "JFK",
        "tons": 12,
        "quoted": True,
        "route": "FRA-LHR-JFK",
        "transit_days": 2,
        "services_fulfilled": ["FRAGILE_HANDLING"],
        "services_not_fulfilled": ["DANGEROUS_GOODS"],
        "price_per_ton": 1240.0,
        "total_price": 14880.0,
        "currency": "USD",
    },
    {"lane_reference": "RFP-T-L02", "origin": "FRA", "destination": "MEX", "quoted": False, "reason_not_served": "x"},
]


def test_sanitize_keeps_tables_and_drops_scripts_and_handlers():
    dirty = (
        '<p onclick="x()">Hi<script>alert(1)</script></p><img src=x onerror=y>'
        '<table><tr><td colspan="2" style="a">1</td></tr></table><a href="javascript:x">l</a>'
    )
    clean = sanitize_html(dirty)
    assert "script" not in clean and "onerror" not in clean and "onclick" not in clean and "<img" not in clean
    assert "style" not in clean and "javascript" not in clean
    assert '<td colspan="2">1</td>' in clean


def test_text_to_html_escapes_and_keeps_paragraphs():
    assert text_to_html("Hi <b>\n\nLine 1\nLine 2") == "<p>Hi &lt;b&gt;</p><p>Line 1<br>Line 2</p>"


def test_table_rows_become_one_text_line_each():
    text = html_to_text("<p>Hello</p>" + table_html(["A", "B"], [["1", "2"], ["only"]]))
    assert text.splitlines() == ["Hello", "", "A | B", "1 | 2", "only"]


def test_quote_html_puts_the_table_at_the_marker_and_passes_the_fact_check():
    body = quote_html("Dear Maya,\n\nPlease see below.\n\n[LANE TABLE]\n\nReply ACCEPT or REJECT.", FACTS)
    assert body.index("Please see below") < body.index("<table>") < body.index("Reply ACCEPT")
    assert "[LANE TABLE]" not in body
    assert "FRA → LHR → JFK" in body and "1,240.00\u00a0USD" in body and "Not served: x" in body
    assert quote_fact_problems(body, FACTS) == []
    assert quote_fact_problems(body.replace("1,240.00", "1,420.00"), FACTS) == [
        "RFP-T-L01: price 1,240.00 USD/ton not stated."
    ]


def test_quote_html_without_marker_inserts_table_after_the_opening():
    body = quote_html("Dear Maya,\n\nThanks.\n\nRegards", FACTS)
    assert body.index("Thanks.") < body.index("<table>") < body.index("Regards")


def test_html_email_has_styled_html_and_plain_text_parts():
    rows = [
        {
            "lane_reference": "RFP-T-L01",
            "origin": "FRA",
            "destination": "JFK",
            "route": "FRA-JFK",
            "tons": 3,
            "services_required": "DANGEROUS_GOODS",
            "services_unmet": "",
            "total_transit_days": 1,
            "max_transit_days": 3,
        }
    ]
    html = email_document(pricing_email_html("Please quote.", rows, "RFP-T"), "RFP-T")
    assert 'style="' in html and "Reference: <b>RFP-T</b>" in html and "Dangerous goods" in html
    msg = build_message("a@x.test", OutboundEmail(to="b@x.test", subject="s", body=html_to_text(html), html=html))
    parsed = message_from_bytes(msg.as_bytes(), policy=policy.default)
    assert parsed.get_body(("html",)) is not None
    assert "RFP-T-L01 | FRA | JFK" in parsed.get_body(("plain",)).get_content()


def test_safe_file_name_strips_paths_and_control_characters():
    assert safe_file_name("../../etc/passwd") == "passwd"
    assert safe_file_name("C:\\temp\\rfp.xlsx") == "rfp.xlsx"
    assert safe_file_name("lanes\r\nFAKE LOG LINE.csv") == "lanesFAKE LOG LINE.csv"
    assert safe_file_name("\u202egnp.exe") == "gnp.exe"
    assert safe_file_name("..hidden") == "hidden"
    assert safe_file_name("") == "upload" and safe_file_name(None, "attachment") == "attachment"
    long = safe_file_name("a" * 500 + ".xlsx")
    assert len(long) == 200 and long.endswith(".xlsx")


def test_editor_html_is_flattened_and_reads_one_row_per_line():
    edited = (
        '<p>Dear Maya,</p><table style="min-width: 50px"><colgroup><col style="min-width: 25px"></colgroup>'
        '<tbody><tr><th colspan="1" rowspan="1"><p>Lane</p></th><th colspan="1" rowspan="1"><p>Price</p></th></tr>'
        '<tr><td colspan="1" rowspan="1"><p>RFP-T-L01</p></td><td colspan="1" rowspan="1"><p>1,240.00</p>'
        "<p>USD</p></td></tr></tbody></table><ul><li><p>one</p></li></ul>"
    )
    clean = sanitize_html(edited)
    assert '<td colspan="1" rowspan="1">1,240.00<br>USD</td>' in clean and "<li>one</li>" in clean
    assert "style" not in clean
    assert html_to_text(clean).splitlines() == [
        "Dear Maya,",
        "",
        "Lane | Price",
        "RFP-T-L01 | 1,240.00 USD",
        "",
        "- one",
    ]
    styled = email_document(clean, "PRP-T")
    assert '<td colspan="1" rowspan="1" style="' in styled
