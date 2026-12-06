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


def _rows(opts: dict[str, str]) -> list[int]:
    """1-based sheet rows: a range ("1-5"), a list ("2,25,73"), or both ("1-3,7")."""
    out: list[int] = []
    for part in opts.get("rows", "1-5").split(","):
        lo, _, hi = part.strip().partition("-")
        out.extend(range(int(lo) - 1, int(hi or lo)))
    return out


# Lane sheets that the mock data can't express, keyed by preset name ("rfp_custom preset=...").
RFP_COLUMNS = [
    "Origin (airport)",
    "Destination (airport)",
    "Tons of freight",
    "Maximum transit time (days)",
    "Shipper email / special requirements",
]
CUSTOM_RFPS: dict[str, list[list[object]]] = {
    # One clean lane so the RFP still runs; the others have airports the app can't use as given.
    "unclear_airports": [
        ["MEX", "CDG", 12.3, 11, "Dangerous goods handling on every leg, please."],
        ["Paris", "JFK", 8.0, 10, "Standard general cargo."],  # a city with two airports (CDG, ORY)
        ["LHR", "", 5.5, 9, "Standard cargo; destination to be confirmed."],  # destination missing
        ["XYZ", "DXB", 20.0, 12, "Standard general cargo."],  # three letters, but no such airport in the network
    ],
    # Hedged or conflicting wording, so requirement confirmation asks a person instead of guessing.
    "hedged_requirements": [
        ["BOG", "ATL", 18.2, 18, "Possibly fragile, we are still checking with the factory."],
        ["ORD", "DXB", 9.4, 9, "No special handling needed, but keep it cool if you can."],
        ["LHR", "MEX", 30.0, 13, "Might contain lithium batteries; DG status to be confirmed."],
    ],
}


def _xlsx(df: pd.DataFrame, sheet: str) -> bytes:
    buf = io.BytesIO()
    df.to_excel(buf, index=False, sheet_name=sheet)
    return buf.getvalue()


def rfp_custom(ctx: AppContext, opts: dict[str, str]) -> tuple[str, str, bytes]:
    preset = opts.get("preset", "")
    if preset not in CUSTOM_RFPS:
        raise ValueError(f"Unknown rfp_custom preset {preset!r}; known: {', '.join(CUSTOM_RFPS)}.")
    df = pd.DataFrame(CUSTOM_RFPS[preset], columns=RFP_COLUMNS)
    return f"rfp_{preset}.xlsx", XLSX, _xlsx(df, "RFP")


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
    "rfp_custom": rfp_custom,
    "rfp_unusual_headers": rfp_unusual_headers,
    "pricing_sheet": pricing_sheet,
}


def build(spec: str, ctx: AppContext) -> tuple[str, str, bytes]:
    name, *rest = spec.split()
    if name not in GENERATORS:
        raise ValueError(f"Unknown attachment generator {name!r}; known: {', '.join(GENERATORS)}.")
    opts = dict(p.split("=", 1) for p in rest)
    return GENERATORS[name](ctx, opts)
