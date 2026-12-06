"""Scenario files (design §8.8).

A scenario is a text file: 'key: value' header lines, a line with '---', then the email body.
Placeholders like {{rfp_ref}} are filled from the running app's data (see context.py).

Header keys:
    description  what the scenario tests
    from         pricing | shipper | other   (which test account sends it)
    subject      subject line (placeholders allowed)
    needs        none | rfp | proposal        (what app data must exist first)
    attachment   generator name and options, e.g. "rfp_sample rows=2-6" (see attachments.py)
    address      'unknown' = a fresh made-up sender address; 'colleague' = another address at the test
                 shipper's company domain (inject transport only)
    spf / dkim / dmarc / spam   authentication results; honoured only by the inject transport
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

SCENARIO_DIR = Path(__file__).parent / "scenarios"
GROUPS = ("pricing", "shipper", "other")
VAR_RE = re.compile(r"\{\{(\w+)\}\}")


@dataclass
class Scenario:
    name: str  # e.g. "pricing/with_reference"
    description: str
    sender: str
    subject: str
    body: str
    needs: str = "none"
    attachment: str | None = None
    unknown_address: bool = False
    colleague_address: bool = False
    auth: dict[str, str] = field(default_factory=dict)

    def variables(self) -> set[str]:
        return set(VAR_RE.findall(self.subject + self.body))


def parse(path: Path) -> Scenario:
    text = path.read_text()
    head, sep, body = text.partition("\n---\n")
    if not sep:
        raise ValueError(f"{path}: missing the '---' line between headers and body.")
    meta: dict[str, str] = {}
    for line in head.splitlines():
        if line.strip() and not line.startswith("#"):
            k, _, v = line.partition(":")
            meta[k.strip().lower()] = v.strip()
    sender = meta.get("from", "")
    if sender not in GROUPS:
        raise ValueError(f"{path}: 'from' must be one of {GROUPS}, got {sender!r}.")
    name = f"{path.parent.name}/{path.stem}"
    return Scenario(
        name=name,
        description=meta.get("description", ""),
        sender=sender,
        subject=meta.get("subject", ""),
        body=body.strip() + "\n",
        needs=meta.get("needs", "none"),
        attachment=meta.get("attachment") or None,
        unknown_address=meta.get("address") == "unknown",
        colleague_address=meta.get("address") == "colleague",
        auth={k: meta[k] for k in ("spf", "dkim", "dmarc", "spam") if k in meta},
    )


def all_scenarios() -> dict[str, Scenario]:
    return {s.name: s for s in (parse(p) for g in GROUPS for p in sorted((SCENARIO_DIR / g).glob("*.txt")))}


def suites() -> dict[str, list[str]]:
    """A suite file lists scenario names, one per line, sent back to back (e.g. several RFPs at once)."""
    out = {}
    for p in sorted((SCENARIO_DIR / "suites").glob("*.txt")):
        out[f"suites/{p.stem}"] = [
            ln.strip() for ln in p.read_text().splitlines() if ln.strip() and not ln.startswith("#")
        ]
    return out


def render(template: str, values: dict[str, str]) -> str:
    def sub(m: re.Match) -> str:
        if m.group(1) not in values:
            raise KeyError(f"No value for {{{{{m.group(1)}}}}}.")
        return values[m.group(1)]

    return VAR_RE.sub(sub, template)
