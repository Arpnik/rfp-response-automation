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
    if "text of an air-freight RFP" in system:
        text = user.split("<<<", 1)[1].rsplit(">>>", 1)[0]
        lanes = []
        for line in text.splitlines():
            # "MEX to CDG", or "Mexico City (MEX) to Paris (CDG)"
            m = _re.search(r"\b([A-Z]{3})\)? to (?:[A-Za-z .]+\()?([A-Z]{3})\b", line)
            if not m:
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
