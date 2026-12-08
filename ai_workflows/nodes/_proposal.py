"""Shared proposal helpers: lane facts for drafting and the shipper's approved address."""

import re

from sqlmodel import Session

from ai_workflows.integrations.email.templates import (
    LANE_TABLE_MARKER,
    html_to_text,
    looks_like_html,
    number,
    route_text,
    services_text,
    table_html,
    text_to_html,
)
from ai_workflows.persistence.repo import approved_address, current_price, lanes_for, selected_route
from models.db.tables import Rfp, Shipper
from models.domain.enums import LaneStatus, Service, ShipperStatus


def lane_facts(s: Session, rfp_id: int) -> list[dict]:
    facts = []
    for ln in lanes_for(s, rfp_id):
        if ln.status == LaneStatus.DECLINED:
            facts.append(
                {
                    "lane_id": ln.id,
                    "lane_reference": ln.lane_ref,
                    "origin": ln.origin,
                    "destination": ln.destination,
                    "tons": ln.tons,
                    "quoted": False,
                    "reason_not_served": ln.decline_reason or "No feasible route",
                }
            )
            continue
        r = selected_route(s, ln.id)
        p = current_price(s, ln.id)
        requested = [x for x in ln.parsed_requirements if x != Service.STANDARD_GENERAL_CARGO]
        unmet = r.services_unmet if r else requested
        facts.append(
            {
                "lane_id": ln.id,
                "lane_reference": ln.lane_ref,
                "origin": ln.origin,
                "destination": ln.destination,
                "tons": ln.tons,
                "quoted": True,
                "route": r.path if r else None,
                "route_id": r.id if r else None,
                "transit_days": r.total_transit_days if r else None,
                "max_transit_days": ln.max_transit_days,
                "services_requested": ln.parsed_requirements,
                "requirements_notes": ln.requirements_notes,
                "services_fulfilled": [x for x in ln.parsed_requirements if x not in unmet],
                "services_not_fulfilled": unmet,
                "price_per_ton": p.price_per_ton if p else None,
                "currency": p.currency if p else "USD",
                "total_price": round(p.price_per_ton * ln.tons, 2) if p and p.price_per_ton else None,
            }
        )
    return facts


def shipper_address(s: Session, rfp: Rfp) -> tuple[str | None, Shipper | None]:
    shipper = s.get(Shipper, rfp.shipper_id) if rfp.shipper_id else None
    if shipper is None or shipper.status != ShipperStatus.ACTIVE:
        return None, shipper
    return approved_address(s, shipper.id, prefer=rfp.sender_address), shipper


QUOTE_COLUMNS = [
    "Lane reference",
    "Origin → Destination",
    "Route",
    "Transit (days)",
    "Tons",
    "Services included",
    "Not available",
    "Price / ton",
    "Lane total",
]


def quote_table_html(facts: list[dict]) -> str:
    """Every lane of the proposal as one table row, from the stored facts; declined lanes say why."""
    rows: list[list[str]] = []
    totals: dict[str, float] = {}
    for f in facts:
        lane = f"{f['origin']} → {f['destination']}"
        if not f["quoted"]:
            rows.append([f["lane_reference"], lane, f"Not served: {f['reason_not_served']}"])
            continue
        cur = f.get("currency") or "USD"
        fulfilled = [x for x in f.get("services_fulfilled") or [] if x != "STANDARD_GENERAL_CARGO"]
        if f.get("total_price"):
            totals[cur] = totals.get(cur, 0) + f["total_price"]
        rows.append(
            [
                f["lane_reference"],
                lane,
                route_text(f.get("route")),
                str(f.get("transit_days") or ""),
                number(f.get("tons"), 1),
                services_text(fulfilled) if fulfilled else "General cargo",
                services_text(f.get("services_not_fulfilled")),
                f"{number(f.get('price_per_ton'), 2)}\u00a0{cur}" if f.get("price_per_ton") is not None else "—",
                f"{number(f.get('total_price'), 2)}\u00a0{cur}" if f.get("total_price") else "—",
            ]
        )
    footer = ["Total for quoted lanes", "; ".join(f"{number(v, 2)} {c}" for c, v in totals.items())] if totals else None
    return table_html(QUOTE_COLUMNS, rows, footer)


def quote_html(text: str, facts: list[dict]) -> str:
    """The drafted quote as HTML: the LLM's text with the lane table where it put the marker (or after the
    opening paragraphs if it left the marker out)."""
    table = quote_table_html(facts)
    if LANE_TABLE_MARKER in text:
        before, _, after = text.partition(LANE_TABLE_MARKER)
        return text_to_html(before) + table + text_to_html(after.replace(LANE_TABLE_MARKER, ""))
    paras = text_to_html(text).split("</p>")
    head, tail = paras[:2], paras[2:]
    return "</p>".join(head) + ("</p>" if tail else "") + table + "</p>".join(tail)


def fallback_quote(proposal_ref: str, contact: str | None, facts: list[dict]) -> tuple[str, str]:
    """Deterministic draft (HTML) used when the LLM fails, so the reviewer always has something to edit."""
    text = (
        f"Dear {contact or 'Customer'},\n\n"
        f"Thank you for your request. Please find our proposal {proposal_ref} below.\n\n"
        f"{LANE_TABLE_MARKER}\n\n"
        "Please reply to this email, keeping the proposal reference in the subject, and state ACCEPT or "
        "REJECT. A short reason is welcome but optional.\n\nKind regards,\nRFP Response Team"
    )
    return f"Proposal {proposal_ref} for your air freight request", quote_html(text, facts)


# Whole-word patterns that show a service is mentioned, whatever the wording ("DG", "hazmat", "cold chain").
SERVICE_WORDS: dict[str, str] = {
    "DANGEROUS_GOODS": r"dangerous|\bhazmat\b|\bdg\b",
    "FRAGILE_HANDLING": r"fragile",
    "HIGH_VALUE_SECURITY": r"high[- ]value|secur",
    "OVERSIZED_CARGO": r"oversize|outsize|out-of-gauge",
    "TEMPERATURE_CONTROLLED_2_8C": r"temperature|\b2\s*[-–]\s*8\b|cold|refrigerat",
}
_BETWEEN_AIRPORTS = r"(?:[^A-Za-z0-9]{1,12}|\s+(?:via|to|then)\s+)"


def _price_forms(price: float) -> list[str]:
    forms = {f"{price:,.2f}", f"{price:.2f}", f"{price:g}", f"{price:,}", str(price)}
    if price == int(price):
        forms |= {f"{int(price):,}", str(int(price))}
    return [f for f in forms if f]


def quote_fact_problems(body: str, facts: list[dict]) -> list[str]:
    """Where the drafted quote doesn't state the stored facts: each lane's reference, route (airports in
    order), price, and unmet services. Shown at Checkpoint 2 as a warning; it never blocks approval.
    The body may be the HTML quote: its table is read one row per line."""
    if looks_like_html(body):
        body = html_to_text(body)
    refs = [f["lane_reference"] for f in facts if f.get("lane_reference")]
    starts = {r: m.start() for r in refs if (m := re.search(re.escape(r), body, re.I))}
    problems: list[str] = []
    for f in facts:
        ref = f["lane_reference"]
        if ref not in starts:
            problems.append(f"{ref}: lane reference not in the email.")
            continue
        # This lane's section: from its reference to the next lane's reference.
        later = [p for p in starts.values() if p > starts[ref]]
        section = body[starts[ref] : min(later, default=len(body))]
        if not f["quoted"]:
            continue
        codes = re.findall(r"[A-Z]{3}", f.get("route") or "")
        if codes and not re.search(_BETWEEN_AIRPORTS.join(codes), section):
            problems.append(f"{ref}: route {' → '.join(codes)} not stated.")
        price = f.get("price_per_ton")
        if price is not None and not any(
            re.search(rf"(?<![\d.,]){re.escape(x)}(?![\d])", section) for x in _price_forms(price)
        ):
            problems.append(f"{ref}: price {price:,.2f} {f.get('currency') or 'USD'}/ton not stated.")
        for svc in f.get("services_not_fulfilled") or []:
            if not re.search(SERVICE_WORDS.get(svc, re.escape(svc)), section, re.I):
                problems.append(f"{ref}: doesn't say {svc.replace('_', ' ').lower()} can't be provided.")
    return problems
