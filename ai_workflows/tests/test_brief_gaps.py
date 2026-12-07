"""Gaps found when checking the app against the brief: written requests in attached files, the quote fact
check, and the column added to proposal_lane on startup."""

import io

from docx import Document
from sqlalchemy import inspect, text

from ai_workflows.nodes._proposal import fallback_quote, quote_fact_problems
from ai_workflows.persistence import db
from ai_workflows.tools.imports.documents import document_text, request_text


def _pdf(line: str) -> bytes:
    """A minimal one-page PDF with one line of text."""
    stream = f"BT /F1 12 Tf 72 720 Td ({line}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)


def _docx(line: str) -> bytes:
    d = Document()
    d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_written_requests_are_read_from_txt_docx_and_pdf():
    assert document_text("req.txt", b"MEX to CDG: dangerous goods") == "MEX to CDG: dangerous goods"
    assert "oversized" in (document_text("req.docx", _docx("FRA to MEX: oversized pieces")) or "")
    assert "fragile" in (document_text("REQ.PDF", _pdf("GRU to SIN: fragile handling")) or "")
    assert document_text("lanes.xlsx", b"x") is None  # spreadsheets are lane tables, not request text
    assert document_text("broken.pdf", b"not a pdf") is None  # unreadable: skipped, the body still counts

    joined = request_text("See the attached request.", [("req.txt", b"MEX to CDG: DG"), ("logo.png", b"\x89PNG")])
    assert joined == "See the attached request.\n\n--- Attached file: req.txt ---\nMEX to CDG: DG"


FACTS = [
    {
        "lane_reference": "RFP-T-L01",
        "origin": "MEX",
        "destination": "CDG",
        "quoted": True,
        "route": "MEX → CDG",
        "transit_days": 11,
        "services_fulfilled": [],
        "services_not_fulfilled": ["DANGEROUS_GOODS"],
        "price_per_ton": 2800.5,
        "currency": "USD",
    },
    {
        "lane_reference": "RFP-T-L02",
        "origin": "DFW",
        "destination": "MEX",
        "quoted": True,
        "route": "DFW → YYZ → MEX",
        "transit_days": 15,
        "services_fulfilled": [],
        "services_not_fulfilled": [],
        "price_per_ton": 1240.0,
        "currency": "USD",
    },
    {"lane_reference": "RFP-T-L03", "origin": "FRA", "destination": "MEX", "quoted": False, "reason_not_served": "x"},
]


def test_quote_fact_check_flags_only_real_mismatches():
    _, body = fallback_quote("PRP-T", "Maya", FACTS)
    assert quote_fact_problems(body, FACTS) == []
    reworded = (
        "RFP-T-L01 MEX–CDG direct: $2,800.50 per ton; we can't offer dangerous-goods handling.\n"
        "RFP-T-L02 DFW via YYZ to MEX, 1,240 USD/t.\nRFP-T-L03: unfortunately we can't serve this lane."
    )
    assert quote_fact_problems(reworded, FACTS) == []
    wrong = "RFP-T-L01 MEX-CDG at 2,800.50 USD.\nRFP-T-L02 DFW-MEX direct at 1,420 USD."
    assert quote_fact_problems(wrong, FACTS) == [
        "RFP-T-L01: doesn't say dangerous goods can't be provided.",  # "CDG" must not count as "DG"
        "RFP-T-L02: route DFW → YYZ → MEX not stated.",
        "RFP-T-L02: price 1,240.00 USD/ton not stated.",
        "RFP-T-L03: lane reference not in the email.",
    ]


def test_startup_adds_the_decline_reason_column_to_an_existing_database(sqlite_db):
    with sqlite_db.begin() as conn:
        conn.execute(text("ALTER TABLE proposal_lane DROP COLUMN decline_reason"))  # a database from before
    assert "decline_reason" not in {c["name"] for c in inspect(sqlite_db).get_columns("proposal_lane")}
    db.init_db()
    db.init_db()  # and again: a no-op once the column exists
    assert "decline_reason" in {c["name"] for c in inspect(sqlite_db).get_columns("proposal_lane")}


def _sample_builders():
    """The table builders used for data/samples/ (Word via python-docx, PDF with ruled cells)."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "data" / "samples" / "send.py"
    spec = importlib.util.spec_from_file_location("samples_send", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_tables_are_read_from_word_pdf_and_txt(tmp_path):
    from ai_workflows.tools.imports.reader import list_sheets, read_sheet
    from ai_workflows.tools.triage.rules import find_lane_table, has_price_table
    from models.domain.email import AttachmentData

    b = _sample_builders()
    lanes = [
        ["Origin", "Destination", "Tons", "Max transit (days)"],
        ["MEX", "CDG", "12.3", "11"],
        ["DFW", "MEX", "36.2", "17"],
    ]
    for build, name in ((b.make_docx, "rfp.docx"), (b.make_pdf, "rfp.pdf")):
        content = build(tmp_path / name, ["Our RFP"], lanes).read_bytes()
        assert list_sheets(content, name) == ["Table 1"]
        data = read_sheet(content, name, "Table 1")
        assert data.headers == lanes[0] and data.rows == [lanes[1], lanes[2]]
        assert find_lane_table([AttachmentData(file_name=name, content=content)]) == (name, "Table 1")

    txt = b"Origin\tDestination\tTons\tMax transit (days)\nMEX\tCDG\t12.3\t11\n"
    assert read_sheet(txt, "lanes.txt").headers == lanes[0]
    letter = b"Hi team,\nplease quote MEX to CDG.\nThanks"
    assert len(read_sheet(letter, "letter.txt").headers) <= 1  # prose: no crash, no columns to map
    assert find_lane_table([AttachmentData(file_name="letter.txt", content=letter)]) is None

    prices = [["Lane reference", "Price per ton", "Currency"], ["RFP-AAAA-L01", "2800", "USD"]]
    assert has_price_table("p.pdf", b.make_pdf(tmp_path / "p.pdf", [], prices).read_bytes())
    assert has_price_table("p.docx", b.make_docx(tmp_path / "p.docx", [], prices).read_bytes())
    assert not has_price_table("letter.pdf", _pdf("Thanks for your request"))  # a PDF without a price table
    assert not has_price_table("logo.png", b"\x89PNG")


def test_keyword_rules_see_every_service_in_a_sentence():
    from ai_workflows.tools.requirements.keywords import apply_keyword_rules
    from models.domain.enums import Service as S

    # The reported case: two services in one sentence, one of them hedged. The rules must not decide on half of it.
    kw = apply_keyword_rules(
        "Temperature-controlled handling is preferred where possible, with careful handling throughout transit.", "L7"
    )
    assert not kw.decided
    assert set(kw.candidates) == {S.TEMPERATURE_CONTROLLED_2_8C, S.FRAGILE_HANDLING}
    # Several services stated plainly in one sentence: all found, decided.
    kw = apply_keyword_rules("Dangerous goods and oversized pieces, with careful handling on every leg.", "L1")
    assert kw.decided and set(kw.services) == {S.DANGEROUS_GOODS, S.OVERSIZED_CARGO, S.FRAGILE_HANDLING}
    # A known service next to a request the rules can't place: not decided on the known one alone.
    kw = apply_keyword_rules("Dangerous goods, keep it cool", "L2")
    assert not kw.decided and kw.candidates == [S.DANGEROUS_GOODS]
    # Unchanged: plain single requests still decide.
    assert apply_keyword_rules("Please arrange dangerous-goods handling on every leg.", "L3").services == [
        S.DANGEROUS_GOODS
    ]


def test_claude_can_return_several_services_and_unsure_ones_per_lane():
    from models.domain.enums import Service as S
    from models.llm.outputs import RequirementExtraction

    schema = RequirementExtraction.model_json_schema()
    for f in ("required_services", "possible_services"):
        assert schema["properties"][f]["type"] == "array"  # a list of fixed services, not one label
    x = RequirementExtraction.model_validate(
        {
            "confidence": 0.6,
            "reasoning": "r",
            "lane_reference": "L7",
            "required_services": ["FRAGILE_HANDLING", "DANGEROUS_GOODS", "FRAGILE_HANDLING"],
            "possible_services": ["TEMPERATURE_CONTROLLED_2_8C", "FRAGILE_HANDLING"],
            "notes": None,
            "ambiguous_phrases": ["preferred where possible"],
        }
    )
    assert x.required_services == [S.FRAGILE_HANDLING, S.DANGEROUS_GOODS]  # duplicates dropped
    assert x.possible_services == [S.TEMPERATURE_CONTROLLED_2_8C]  # never both required and possible
