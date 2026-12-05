"""Shared pricing helpers: the lane table sent to pricing, and which lanes still need a price."""

import csv
import io

from sqlmodel import Session

from ai_workflows.persistence.repo import active_lanes, current_price, selected_route
from models.db.tables import Lane
from models.domain.email import AttachmentData
from models.domain.enums import LaneStatus

CSV_COLUMNS = [
    "lane_reference",
    "origin",
    "destination",
    "route",
    "tons",
    "services_required",
    "services_unmet",
    "total_transit_days",
    "max_transit_days",
    "price_per_ton",
    "currency",
]


def priceable_lanes(s: Session, rfp_id: int) -> list[Lane]:
    return [ln for ln in active_lanes(s, rfp_id) if ln.status in (LaneStatus.ROUTED, LaneStatus.PRICED)]


def lane_rows(s: Session, lanes: list[Lane]) -> list[dict]:
    rows = []
    for ln in lanes:
        r = selected_route(s, ln.id)
        rows.append(
            {
                "lane_reference": ln.lane_ref,
                "origin": ln.origin,
                "destination": ln.destination,
                "route": r.path if r else "",
                "tons": ln.tons,
                "services_required": "; ".join(ln.parsed_requirements),
                "services_unmet": "; ".join(r.services_unmet) if r else "",
                "total_transit_days": r.total_transit_days if r else "",
                "max_transit_days": ln.max_transit_days,
                "price_per_ton": "",
                "currency": "USD",
            }
        )
    return rows


def lane_table_text(rows: list[dict]) -> str:
    lines = []
    for r in rows:
        unmet = f" | NOT available: {r['services_unmet']}" if r["services_unmet"] else ""
        lines.append(
            f"{r['lane_reference']} | {r['route']} | {r['tons']} t | services: "
            f"{r['services_required'] or 'none'}{unmet} | transit {r['total_transit_days']} d "
            f"(max {r['max_transit_days']} d)"
        )
    return "\n".join(lines)


def lane_csv(rows: list[dict], name: str) -> AttachmentData:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    w.writeheader()
    w.writerows(rows)
    return AttachmentData(file_name=name, content_type="text/csv", content=buf.getvalue().encode())


def pricing_status(s: Session, rfp_id: int) -> tuple[list[Lane], list[Lane], list[Lane]]:
    """(priced, missing, unclear) among the lanes that need a price."""
    priced, missing, unclear = [], [], []
    for ln in priceable_lanes(s, rfp_id):
        p = current_price(s, ln.id)
        if p is None:
            missing.append(ln)
        elif p.unclear or p.price_per_ton is None:
            unclear.append(ln)
        else:
            priced.append(ln)
    return priced, missing, unclear
