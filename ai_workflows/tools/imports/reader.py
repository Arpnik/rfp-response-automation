"""Read CSV and Excel files into headers + rows (design §6.2 step 1). Deterministic."""

import hashlib
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

EXCEL_SUFFIXES = {".xlsx", ".xlsm", ".xls"}


@dataclass
class SheetData:
    sheet_name: str | None
    headers: list[str]
    rows: list[list[Any]]  # values, header row excluded; source row number = index + 2


def file_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def is_excel(file_name: str) -> bool:
    return Path(file_name).suffix.lower() in EXCEL_SUFFIXES


def list_sheets(content: bytes, file_name: str) -> list[str]:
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
    if is_excel(file_name):
        df = pd.read_excel(io.BytesIO(content), sheet_name=sheet_name or 0, header=None, dtype=object)
    else:
        text = content.decode("utf-8-sig", errors="replace")
        df = pd.read_csv(io.StringIO(text), header=None, dtype=object, skip_blank_lines=True, sep=None, engine="python")
    df = df.dropna(how="all").dropna(axis=1, how="all")
    if df.empty:
        return SheetData(sheet_name, [], [])
    headers = [
        str(h).strip() if h is not None and not (isinstance(h, float) and pd.isna(h)) else f"column_{i + 1}"
        for i, h in enumerate(df.iloc[0].tolist())
    ]
    rows = [[_clean(v) for v in r] for r in df.iloc[1:].itertuples(index=False, name=None)]
    return SheetData(sheet_name, headers, rows)
