"""One reader for every email: body and every attachment, structured or not, as text for Claude."""

import io

import pandas as pd
from docx import Document

from ai_workflows.tools.imports.documents import CUT_MARK, document_text, read_email
from models.domain.email import AttachmentData


def _xlsx() -> bytes:
    out = io.BytesIO()
    with pd.ExcelWriter(out) as w:
        pd.DataFrame([["RFP-7Q2K-L01", 2100]], columns=["Lane", "Price"]).to_excel(w, sheet_name="Rates", index=False)
        pd.DataFrame([["valid", "30 days"]], columns=["k", "v"]).to_excel(w, sheet_name="Terms", index=False)
    return out.getvalue()


def test_spreadsheets_and_text_files_are_read():
    assert document_text("r.csv", b"lane,price\nRFP-7Q2K-L01,2100\n") == "lane,price\nRFP-7Q2K-L01,2100"
    text = document_text("r.xlsx", _xlsx())
    assert "[Sheet: Rates]\nLane | Price\nRFP-7Q2K-L01 | 2100" in text and "[Sheet: Terms]" in text
    assert document_text("notes.md", b"# Lanes\nMEX to CDG") == "# Lanes\nMEX to CDG"


def test_pdf_tables_are_added_as_rows_after_the_page_text(tmp_path):
    from ai_workflows.tests.test_brief_gaps import _sample_builders

    b = _sample_builders()
    rows = [["Origin", "Destination", "Tons"], ["AMS", "DXB", "14.2"]]
    pdf = b.make_pdf(tmp_path / "r.pdf", ["Our lanes:"], rows, ["Lane 7 - AMS to DFW, 12 tons."]).read_bytes()
    text = document_text("r.pdf", pdf)
    assert text.index("Our lanes:") < text.index("[Table 1 in r.pdf]")
    assert "Origin | Destination | Tons\nAMS | DXB | 14.2" in text and "Lane 7 - AMS to DFW" in text


def test_word_tables_keep_their_rows_one_row_tables_too():
    doc = Document()
    doc.add_paragraph("Our rates:")
    t = doc.add_table(rows=1, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "RFP-7Q2K-L01", "2100 USD"
    buf = io.BytesIO()
    doc.save(buf)
    assert document_text("r.docx", buf.getvalue()) == "Our rates:\nRFP-7Q2K-L01 | 2100 USD"


def test_one_reader_for_every_email():
    atts = [
        AttachmentData(file_name="a.txt", content=b"L01 2100"),
        AttachmentData(file_name="rates.csv", content=b"lane,price\nL02,1900\n"),
        AttachmentData(file_name="logo.png", content=b"\x89PNG"),
        AttachmentData(file_name="bad.xlsx", content=b"nope"),
    ]
    read = read_email("Body", atts)
    assert read.text.startswith("Body\n\n--- Attached file: a.txt ---\nL01 2100")
    assert "--- Attached file: rates.csv ---\nlane,price\nL02,1900" in read.text
    assert "--- Attached file: logo.png (could not be read as text) ---" in read.text
    assert read.read == ["a.txt", "rates.csv"] and read.not_read == ["logo.png", "bad.xlsx"]
    assert not read.truncated


def test_a_long_email_is_cut_off_visibly():
    read = read_email("x" * 50, [], limit=20)
    assert read.truncated and read.text == "x" * 20 + "\n" + CUT_MARK


def test_a_line_break_inside_a_cell_keeps_the_row_on_one_line():
    from ai_workflows.tools.imports.documents import _row

    assert _row(["AMS", "DXB", "Dangerous\ngoods  handling", None]) == "AMS | DXB | Dangerous goods handling | "
