"""Shared pricing helpers: the lane table sent to pricing, which lanes still need a price, and price checks."""

import csv
import hashlib
import io
import math

from sqlmodel import Session

from ai_workflows.integrations.email.templates import number, route_text, service_label, table_html
from ai_workflows.persistence.repo import active_lanes, current_price, lanes_for, selected_route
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


def price_problem(price: object) -> str | None:
    """Why a price per ton can't be used, or None if it's valid: it must be a finite number above 0."""
    if price is None or isinstance(price, bool):
        return "No price given."
    try:
        value = float(price)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return f"'{price}' is not a number."
    if not math.isfinite(value):
        return f"'{price}' is not a valid number."
    if value <= 0:
        return f"Price must be greater than 0; got {value:g}."
    return None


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


PRICING_COLUMNS = [
    "Lane reference",
    "Origin",
    "Destination",
    "Route",
    "Tons",
    "Services required",
    "Not available",
    "Transit (days)",
    "Max transit (days)",
    "Price / ton (USD)",
]


def lane_table_html(rows: list[dict]) -> str:
    """The lanes as an HTML table for the pricing team; the price column is left blank for them."""

    def services(value: str) -> str:
        return ", ".join(service_label(x) for x in value.split("; ") if x) or "—"

    return table_html(
        PRICING_COLUMNS,
        [
            [
                r["lane_reference"],
                r["origin"],
                r["destination"],
                route_text(r["route"]),
                number(r["tons"], 1),
                services(r["services_required"]),
                services(r["services_unmet"]) if r["services_unmet"] else "—",
                str(r["total_transit_days"]),
                str(r["max_transit_days"] or ""),
                "",
            ]
            for r in rows
        ],
    )


def pricing_email_html(intro: str, rows: list[dict], rfp_ref: str, *, ask_csv: bool = True) -> str:
    """The pricing email: an intro paragraph, the lane table, and how to reply."""
    tips = [
        "Partial replies are fine: send prices for some lanes now and the rest later.",
        "Keep the lane reference next to each price.",
        f"Reply to this email, or if you write a new email, keep the reference {rfp_ref} in its subject.",
    ]
    if ask_csv:
        tips.append("Or fill in the <b>price_per_ton</b> column of the attached CSV and send it back.")
    return (
        f"<p>Hello Pricing team,</p><p>{intro}</p>"
        + lane_table_html(rows)
        + "<p><b>How to reply</b></p><ul>"
        + "".join(f"<li>{t}</li>" for t in tips)
        + "</ul><p>Thank you,<br>RFP Response Team</p>"
    )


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


def pricing_lane_table(s: Session, rfp_id: int) -> list[dict]:
    """Every lane of the RFP, as the LLM sees it when it reads a pricing reply: the same facts as the
    request's table, plus whether the lane already has a price (a reply may revise it). Lanes that were not
    sent for pricing (declined, or with no feasible route) are listed too, marked "not_priced", so a price
    the reply gives for them is never matched to a neighbouring lane by mistake."""
    priced, missing, unclear = pricing_status(s, rfp_id)
    state = {ln.id: "priced" for ln in priced} | {ln.id: "missing" for ln in missing}
    state |= {ln.id: "unclear" for ln in unclear}
    lanes = lanes_for(s, rfp_id)
    out = []
    for ln, row in zip(lanes, lane_rows(s, lanes), strict=True):
        status = state.get(ln.id, "not_priced")
        p = current_price(s, ln.id) if status == "priced" else None
        out.append(
            {
                "lane_reference": ln.lane_ref,
                "origin": ln.origin,
                "destination": ln.destination,
                "route": route_text(row["route"]) if row["route"] else None,
                "tons": ln.tons,
                "services_required": [service_label(x) for x in ln.parsed_requirements],
                "services_not_available": [service_label(x) for x in row["services_unmet"].split("; ") if x],
                "total_transit_days": row["total_transit_days"] if row["route"] else None,
                "max_transit_days": ln.max_transit_days,
                "price_status": status,
                "not_priced_reason": None if status != "not_priced" else _not_priced_reason(ln),
                "current_price_per_ton": p.price_per_ton if p else None,
                "currency": p.currency if p else None,
            }
        )
    return out


def _not_priced_reason(ln: Lane) -> str:
    if ln.status == LaneStatus.DECLINED:
        return f"declined: {ln.decline_reason}" if ln.decline_reason else "declined"
    if ln.status == LaneStatus.INFEASIBLE:
        return "no feasible route"
    return f"not sent for pricing (status {ln.status})"


# ---------- mock pricing team (dev / demo) ----------


def mock_price(lane_ref: str) -> int:
    """A stable made-up price per ton (USD), so reruns quote the same numbers. Shared with the simulator."""
    h = int(hashlib.sha256(lane_ref.encode()).hexdigest(), 16)
    return 900 + (h % 220) * 10


def mock_pricing_reply(s: Session, rfp_id: int, rfp_ref: str) -> tuple[str, str, int]:
    """(subject, body, lanes) of a pricing-team reply pricing every lane still missing or unclear. Like a
    real reply, each price names the special services it includes."""
    _priced, missing, unclear = pricing_status(s, rfp_id)
    lines = []
    for ln in missing + unclear:
        r = selected_route(s, ln.id)
        unmet = set(r.services_unmet) if r else set()
        services = [x for x in ln.parsed_requirements if x not in unmet and x != "STANDARD_GENERAL_CARGO"]
        incl = f", incl. {', '.join(x.replace('_', ' ').lower() for x in services)}" if services else ""
        lines.append(f"{ln.lane_ref}  {ln.origin} -> {ln.destination}: {mock_price(ln.lane_ref):,} USD per ton{incl}")
    body = (
        f"Hi team,\n\nRates for {rfp_ref} below, all-in per ton:\n\n" + "\n".join(lines) + "\n\n"
        "Valid for 30 days.\n\nRegards,\nPricing Desk"
    )
    return f"Re: [{rfp_ref}] Pricing request", body, len(lines)
