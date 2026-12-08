"""Fake LLM that replays recorded responses, so LLM-node tests are stable (design §16)."""

import json
import re as _re
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from ai_workflows.integrations.email.client import build_message
from models.domain.email import OutboundEmail


class FakeLLM:
    """responder(system, user) -> dict (the JSON the model would return), or a str for raw text."""

    def __init__(self, responder: Callable[[str, str], Any], stop_reason: str = "end_turn"):
        self.responder = responder
        self.stop_reason = stop_reason
        self.calls: list[dict[str, Any]] = []
        self._model_kwargs = {"model": "fake", "max_tokens": 100}

    def chat(self, messages, **kwargs):
        system, user = messages[0].content, messages[1].content
        self.calls.append({"system": system, "user": user, "kwargs": kwargs})
        out = self.responder(system, user)
        text = out if isinstance(out, str) else json.dumps(out)
        usage = SimpleNamespace(input_tokens=10, output_tokens=5)
        return SimpleNamespace(
            message=SimpleNamespace(content=text), raw={"usage": usage, "stop_reason": self.stop_reason}
        )


def decision(confidence: float = 0.95, reasoning: str = "because", evidence=None, **fields):
    return {"confidence": confidence, "reasoning": reasoning, "evidence": evidence or [], **fields}


# ---------- a rule-based fake that answers every prompt in the app ----------


def _json_after(user: str, marker: str):
    i = user.index(marker)
    start = user.index("[", i)
    return json.loads(user[start : user.rindex("]") + 1])


def smart_responder(system: str, user: str):
    if "You triage email" in system:
        return decision(0.95, "marketing", label="other")
    if "map spreadsheet column headers" in system:
        return {"mappings": []}
    if "special services the shipper requires" in system:
        from ai_workflows.tools.requirements.keywords import apply_keyword_rules
        from models.domain.enums import Service

        lanes = _json_after(user, "Lanes (JSON")
        shared = user.split("<<<", 1)[1].split(">>>", 1)[0].strip()
        out = []
        for ln in lanes:
            ln["note"] = ln["note"] or shared
            kw = apply_keyword_rules(ln["note"], ln["lane_reference"])
            services = [x.value for x in kw.services]
            if "between 2 and 8 degrees" in ln["note"]:
                services = sorted(set(services) | {Service.TEMPERATURE_CONTROLLED_2_8C.value})
            out.append(
                decision(
                    0.95,
                    "from the note",
                    [{"source_id": ln["lane_reference"], "quote": ln["note"][:40]}],
                    lane_reference=ln["lane_reference"],
                    required_services=services,
                    notes="on every leg" if "every leg" in ln["note"] else None,
                    ambiguous_phrases=[],
                )
            )
        return {"lanes": out}
    if "return every lane (one origin-destination pair)" in system:
        text = user.split("<<<", 1)[1].rsplit(">>>", 1)[0]
        lanes = _table_lanes(text)
        seen = {(ln["origin"], ln["destination"]): ln for ln in lanes}
        for line in text.splitlines():
            # "MEX to CDG", or "Mexico City (MEX) to Paris (CDG)"
            m = _re.search(r"\b([A-Z]{3})\)? to (?:[A-Za-z .]+\()?([A-Z]{3})\b", line)
            if not m:
                continue
            if (m.group(1), m.group(2)) in seen:  # a sentence about a table lane: merged into its requirements
                ln = seen[(m.group(1), m.group(2))]
                if line.strip() not in (ln["requirements_text"] or ""):
                    ln["requirements_text"] = " ".join(x for x in (ln["requirements_text"], line.strip()) if x)
                continue
            tons = _re.search(r"(\d+(?:\.\d+)?) tons", line)
            days = _re.search(r"(\d+) days", line)
            lanes.append(
                {
                    "origin": m.group(1),
                    "destination": m.group(2),
                    "tons": float(tons.group(1)) if tons else None,
                    "max_transit_days": int(days.group(1)) if days else None,
                    "requirements_text": line.split(":", 1)[1].strip() if ":" in line else None,
                }
            )
        why = None if lanes else "No origin-destination pairs in the text."
        return decision(
            0.95 if lanes else 0.2, "lanes from the text", lanes=lanes, cannot_parse=not lanes, cannot_parse_reason=why
        )
    if "extract prices from a reply" in system:
        body = user.split("Body:", 1)[1]
        if "unreadable" in body:
            return decision(
                0.3, "garbled", lanes=[], cannot_parse=True, cannot_parse_reason="the rate sheet is garbled"
            )
        lanes = []
        for m in _re.finditer(r"(RFP-\w{4}-L\d+)[^\d\n]*(\d[\d,]*(?:\.\d+)?)[^\n]*", body):
            per_kg = "kg" in m.group(0)
            lanes.append(
                {
                    "lane_reference": m.group(1),
                    "price_per_ton": float(m.group(2).replace(",", "")),
                    "currency": "USD",
                    "unclear": per_kg,
                    "unclear_reason": "quoted per kg" if per_kg else None,
                }
            )
        return decision(0.95, "prices by reference", lanes=lanes)
    if "draft a proposal email" in system:
        ref = _re.search(r"PRP-\w{4}", user).group(0)
        return decision(
            0.9,
            "drafted",
            subject=f"Proposal {ref}",
            body=f"Dear Maya,\nProposal {ref}.\nReply ACCEPT or REJECT.",
            lane_summaries=[],
        )
    if "classify a shipper's reply" in system:
        body = user.split("Body:", 1)[1].lower()
        ref = _re.search(r"PRP-\w{4}", user.split("Subject:", 1)[1])
        intent = (
            "accept" if "accept" in body else "reject" if "reject" in body else "question" if "?" in body else "other"
        )
        reason = body.split("because", 1)[1].strip(" .\n<>") if "because" in body else None
        return decision(
            0.95,
            "explicit",
            intent=intent,
            proposal_reference=ref.group(0) if ref else None,
            reason=reason,
            question="what?" if intent == "question" else None,
            proposed_kickoff_time=None,
        )
    if "sender's name and company" in system:
        return decision(0.9, "signature", sender_name="Maya", company_name="Acme Shipping")
    return decision(0.9, "draft", subject="Re: your reply", body="Hello,\nPlease reply ACCEPT or REJECT.")


class FakeSender:
    def __init__(self, address: str):
        self.address = address
        self.sent: list[OutboundEmail] = []

    def send(self, email: OutboundEmail):
        msg = build_message(self.address, email)
        self.sent.append(email)
        return msg["Message-ID"], msg


_COLS = {
    "origin": ("origin", "from", "pol"),
    "destination": ("destination", "dest", "to", "pod"),
    "tons": ("tons", "tonnes", "weight", "ton"),
    "max_transit_days": ("max_transit_days", "maximum transit", "max transit", "transit", "days"),
    "requirements_text": ("requirements", "special", "notes", "handling"),
}


def _cells(line: str) -> list[str]:
    for sep in (" | ", "\t", ";", ","):
        if sep in line:
            return [c.strip() for c in line.split(sep)]
    return [line.strip()]


def _num(v: str | None, kind=float):
    try:
        return kind(float(str(v).replace(",", "."))) if v not in (None, "") else None
    except ValueError:
        return None


def _table_lanes(text: str) -> list[dict]:
    """Lanes from table rows in the text (a CSV, a sheet, or a document table given as rows), the way Claude
    reads a header and its rows: a header naming origin and destination, then one lane per row."""
    lanes, cols = [], None
    for line in text.splitlines():
        cells = _cells(line)
        low = [c.lower() for c in cells]
        found = {
            f: next(
                (i for i, c in enumerate(low) if any(c.startswith(n) or (len(n) > 3 and n in c) for n in names)), None
            )
            for f, names in _COLS.items()
        }
        if found["origin"] is not None and found["destination"] is not None and len(cells) > 1:
            cols = found
            continue
        if cols is None or len(cells) < 2:
            if not line.strip():
                cols = None
            continue

        def get(f, cells=cells, cols=cols):
            i = cols[f]
            return cells[i] if i is not None and i < len(cells) else None

        o, d = (get("origin") or "").upper(), (get("destination") or "").upper()
        if not (_re.fullmatch(r"[A-Z]{3}", o) and _re.fullmatch(r"[A-Z]{3}", d)):
            continue
        req = get("requirements_text")
        lanes.append(
            {
                "origin": o,
                "destination": d,
                "tons": _num(get("tons")),
                "max_transit_days": _num(get("max_transit_days"), int),
                "requirements_text": req or None,
            }
        )
    return lanes
