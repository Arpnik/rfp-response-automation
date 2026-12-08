"""Read tables into headers + rows (design §6.2 step 1): CSV or delimited .txt, Excel sheets, and the tables
inside Word (.docx) and PDF files (each table is offered like a sheet). Deterministic: no AI."""

import csv
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

EXCEL_SUFFIXES = {".xlsx", ".xlsm", ".xls"}
DOCUMENT_SUFFIXES = {".docx", ".pdf"}
# Every file type a table can be read from (uploads, RFP attachments, pricing-reply attachments).
TABLE_SUFFIXES = (".csv", ".txt", ".xlsx", ".xlsm", ".xls", ".docx", ".pdf")


@dataclass
class SheetData:
    sheet_name: str | None
    headers: list[str]
    rows: list[list[Any]]  # values, header row excluded; source row number = index + 2


def file_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def is_excel(file_name: str) -> bool:
    return Path(file_name).suffix.lower() in EXCEL_SUFFIXES


def is_document(file_name: str) -> bool:
    return Path(file_name).suffix.lower() in DOCUMENT_SUFFIXES


def document_tables(content: bytes, file_name: str, min_rows: int = 2) -> list[list[list[Any]]]:
    """Every table in a .docx or text-based .pdf, as rows of cell text (empty rows dropped). An import needs
    a header and at least one row (min_rows=2); text for Claude keeps one-row tables too."""
    tables: list[list[list[Any]]] = []
    try:
        if file_name.lower().endswith(".docx"):
            from docx import Document

            for t in Document(io.BytesIO(content)).tables:
                tables.append([[c.text.strip() for c in r.cells] for r in t.rows])
        else:
            import pdfplumber

            with pdfplumber.open(io.BytesIO(content)) as pdf:
                for page in pdf.pages:
                    tables += [[[(c or "").strip() for c in r] for r in t] for t in page.extract_tables()]
    except Exception:  # damaged or encrypted file: treated as having no table, never a crash
        return []
    tables = [[r for r in t if any(r)] for t in tables]
    return [t for t in tables if len(t) >= min_rows]


def list_sheets(content: bytes, file_name: str) -> list[str]:
    if is_document(file_name):
        return [f"Table {i}" for i in range(1, len(document_tables(content, file_name)) + 1)]
    if not is_excel(file_name):
        return []
    with pd.ExcelFile(io.BytesIO(content)) as x:
        return [str(s) for s in x.sheet_names]


def _clean(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float) and pd.isna(v):
        return None
    if hasattr(v, "item"):  # numpy scalar
        return v.item()
    return v


def read_sheet(content: bytes, file_name: str, sheet_name: str | None = None) -> SheetData:
    if is_document(file_name):
        tables = document_tables(content, file_name)
        i = int(sheet_name.removeprefix("Table ")) - 1 if sheet_name else 0
        if not tables or not 0 <= i < len(tables):
            return SheetData(sheet_name, [], [])
        df = pd.DataFrame(tables[i], dtype=object).replace("", None)
    elif is_excel(file_name):
        df = pd.read_excel(io.BytesIO(content), sheet_name=sheet_name or 0, header=None, dtype=object)
    else:
        text = content.decode("utf-8-sig", errors="replace")
        try:
            df = pd.read_csv(
                io.StringIO(text), header=None, dtype=object, skip_blank_lines=True, sep=None, engine="python"
            )
        except (pd.errors.ParserError, csv.Error):  # prose, not a table (e.g. a .txt letter)
            return SheetData(sheet_name, [], [])
    df = df.dropna(how="all").dropna(axis=1, how="all")
    if df.empty:
        return SheetData(sheet_name, [], [])
    headers = [
        str(h).strip() if h is not None and not (isinstance(h, float) and pd.isna(h)) else f"column_{i + 1}"
        for i, h in enumerate(df.iloc[0].tolist())
    ]
    rows = [[_clean(v) for v in r] for r in df.iloc[1:].itertuples(index=False, name=None)]
    return SheetData(sheet_name, headers, rows)


def table_problem(content: bytes, file_name: str) -> str | None:
    """Why a file can't be imported as a table (None if it holds one): e.g. a request letter with no table.
    Excel workbooks are left to the sheet picker."""
    if is_excel(file_name):
        return None
    try:
        names = list_sheets(content, file_name)
        if is_document(file_name) and not names:
            return f"No table found in {file_name}."
        data = read_sheet(content, file_name, names[0] if names else None)
    except Exception as e:  # corrupt or unreadable file
        return f"Could not read {file_name}: {e}"
    if len(data.headers) < 2 or not data.rows:
        return f"No table found in {file_name}: it needs a header row and at least one row of data."
    return None
