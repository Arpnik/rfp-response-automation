"""Attachment generators. A scenario names one with options, e.g. 'rfp_sample rows=2-6'."""

import io
from collections.abc import Callable
from pathlib import Path

import pandas as pd

from scripts.simulator.context import AppContext

DATA = Path(__file__).resolve().parents[2] / "data" / "Air_Freight_RFP_Mock_Data.xlsx"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# Headers that are not plain aliases, so the column-mapping step (and maybe its review) runs.
UNUSUAL_RFP_HEADERS = {
    "Origin (airport)": "From Airport",
    "Destination (airport)": "Arrive At",
    "Tons of freight": "Weight (t)",
    "Maximum transit time (days)": "Must arrive within (days)",
    "Shipper email / special requirements": "Handling notes",
}


def _rows(opts: dict[str, str]) -> slice:
    lo, _, hi = opts.get("rows", "1-5").partition("-")
    return slice(int(lo) - 1, int(hi or lo))


def _xlsx(df: pd.DataFrame, sheet: str) -> bytes:
    buf = io.BytesIO()
    df.to_excel(buf, index=False, sheet_name=sheet)
    return buf.getvalue()


def rfp_sample(ctx: AppContext, opts: dict[str, str]) -> tuple[str, str, bytes]:
    df = pd.read_excel(DATA, sheet_name="Shipper RFP").iloc[_rows(opts)]
    return "rfp_lanes.xlsx", XLSX, _xlsx(df, "RFP")


def rfp_unusual_headers(ctx: AppContext, opts: dict[str, str]) -> tuple[str, str, bytes]:
    df = pd.read_excel(DATA, sheet_name="Shipper RFP").iloc[_rows(opts)].rename(columns=UNUSUAL_RFP_HEADERS)
    return "Lanes 2027 tender.xlsx", XLSX, _xlsx(df, "Tender")


def pricing_sheet(ctx: AppContext, opts: dict[str, str]) -> tuple[str, str, bytes]:
    """Pricing reply as a spreadsheet with column names the app has never seen."""
    df = pd.DataFrame(
        [
            {"Booking Code": x.ref, "Orig": x.origin, "Dest": x.destination, "All-in USD/t": x.price, "Ccy": "USD"}
            for x in ctx.lanes or []
        ]
    )
    return f"{ctx.rfp_ref}_rates.xlsx", XLSX, _xlsx(df, "Rates")


GENERATORS: dict[str, Callable[[AppContext, dict[str, str]], tuple[str, str, bytes]]] = {
    "rfp_sample": rfp_sample,
    "rfp_unusual_headers": rfp_unusual_headers,
    "pricing_sheet": pricing_sheet,
}


def build(spec: str, ctx: AppContext) -> tuple[str, str, bytes]:
    name, *rest = spec.split()
    if name not in GENERATORS:
        raise ValueError(f"Unknown attachment generator {name!r}; known: {', '.join(GENERATORS)}.")
    opts = dict(p.split("=", 1) for p in rest)
    return GENERATORS[name](ctx, opts)
