"""The text of an email for Claude: its body, then each attached file's text under its name.

One reader for every email the app gets (inbox triage, a shipper's RFP, a pricing reply): `read_email`.
Claude extracts the structured data (lanes, prices) from it, whatever mix it is: prose, a table typed in
the body, spreadsheets, or PDF / Word / text files holding prose, tables, or both.

- Text files (.txt, .md, .json): as written.
- CSV / TSV: as written (one row per line).
- Excel: every sheet, "[Sheet: name]" then one row per line, cells separated by " | ".
- Word: the paragraphs, then each table as rows.
- PDF: the page text, then each table found on the pages as rows (a PDF's plain text often breaks table
  rows apart; the rows keep them together). Tables are read by `reader.document_tables`, the import's code.
- Anything else (images, scans, unknown types): no text; `read_email` can still name the file.
"""

import io
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

from ai_workflows.tools.imports.reader import document_tables, list_sheets, read_sheet
from models.domain.email import AttachmentData

log = logging.getLogger(__name__)

PLAIN_EXT = (".txt", ".md", ".json")
TEXT_EXT = (*PLAIN_EXT, ".docx", ".pdf")
SHEET_EXT = (".csv", ".tsv", ".xlsx", ".xlsm", ".xls")
READABLE_EXT = TEXT_EXT + SHEET_EXT
MAX_CHARS = 60_000  # per file: keeps one huge attachment from crowding out the others
MAX_EMAIL_CHARS = 100_000  # a whole email with every attachment


def _row(cells: list) -> str:
    """One table row on one line: a line break inside a cell ("Dangerous\ngoods handling") becomes a space."""
    return " | ".join("" if c is None else " ".join(str(c).split()) for c in cells)


def _docx_text(file_name: str, content: bytes) -> str:
    """The paragraphs, then each table with one row per line (tables read by the import's own reader)."""
    from docx import Document

    paragraphs = [p.text for p in Document(io.BytesIO(content)).paragraphs]
    tables = ["\n".join(_row(r) for r in t) for t in document_tables(content, file_name, min_rows=1)]
    return "\n".join(paragraphs + tables)


def _tables_text(file_name: str, content: bytes) -> str:
    tables = document_tables(content, file_name, min_rows=1)
    return "\n\n".join(f"[Table {i} in {file_name}]\n" + "\n".join(_row(r) for r in t) for i, t in enumerate(tables, 1))


def _sheet_text(file_name: str, content: bytes) -> str:
    """Every sheet of a spreadsheet: its name in brackets, then its rows (headers included)."""
    if file_name.lower().endswith((".csv", ".tsv")):
        return content.decode("utf-8-sig", errors="replace")
    parts = []
    for name in list_sheets(content, file_name):
        data = read_sheet(content, file_name, name)
        rows = [data.headers, *data.rows] if data.headers else []
        parts.append(f"[Sheet: {name}]\n" + "\n".join(_row(r) for r in rows))
    return "\n\n".join(parts)


def document_text(file_name: str, content: bytes) -> str | None:
    """The file's text, or None if it isn't a supported file or can't be read (e.g. a scanned PDF or an
    image)."""
    name = file_name.lower()
    kind = next((ext for ext in READABLE_EXT if name.endswith(ext)), None)
    if kind is None:
        return None
    try:
        if kind in PLAIN_EXT:
            text = content.decode("utf-8", errors="replace")
        elif kind == ".docx":
            text = _docx_text(file_name, content)
        elif kind == ".pdf":
            from pypdf import PdfReader

            pages = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(content)).pages)
            tables = _tables_text(file_name, content)
            text = pages + (f"\n\n{tables}" if tables and pages.strip() else tables)
        else:
            text = _sheet_text(file_name, content)
    except Exception as e:  # corrupt or encrypted file: the email body is still used
        # The file name and the parser's message come from the sender, so neither is logged (log injection).
        log.warning("Could not read an attached %s document (%s)", kind, type(e).__name__)
        return None
    text = text.strip()
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n" + CUT_MARK.replace("this email", "this file")
    return text or None


@dataclass
class EmailText:
    text: str  # the body, then each attachment under "--- Attached file: name ---"
    read: list[str] = field(default_factory=list)  # files whose text is included
    not_read: list[str] = field(default_factory=list)  # images, scans, unknown types, damaged files
    truncated: bool = False  # the email was longer than MAX_EMAIL_CHARS and was cut off


CUT_MARK = "[... the rest of this email was cut off: it is longer than the app sends to Claude ...]"


def read_email(body: str, attachments: Sequence[AttachmentData], limit: int = MAX_EMAIL_CHARS) -> EmailText:
    """An email as one text for Claude. A file that couldn't be read is still listed by name, so Claude knows
    something may be missing; a text cut off at `limit` ends with a visible mark, never silently."""
    out = EmailText("")
    parts = [body.strip()] if body and body.strip() else []
    for a in attachments:
        text = document_text(a.file_name, a.content)
        if text:
            out.read.append(a.file_name)
            parts.append(f"--- Attached file: {a.file_name} ---\n{text}")
        else:
            out.not_read.append(a.file_name)
            parts.append(f"--- Attached file: {a.file_name} (could not be read as text) ---")
    text = "\n\n".join(parts)
    if len(text) > limit:
        text, out.truncated = text[:limit] + "\n" + CUT_MARK, True
    out.text = text
    return out
