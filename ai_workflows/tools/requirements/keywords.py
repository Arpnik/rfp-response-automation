"""Deterministic keyword rules for lane requirements (design D1). The LLM handles what these can't decide.

A note is decided here only when every clause that asks for something is explained by a known phrase
and nothing is negated or hedged. Anything else goes to the LLM.
"""

import re
from dataclasses import dataclass, field

from models.domain.enums import Service

PATTERNS: list[tuple[Service, re.Pattern[str]]] = [
    (
        Service.STANDARD_GENERAL_CARGO,
        re.compile(
            r"standard general cargo|general cargo|no (?:special|additional) (?:services|handling|requirements)|"
            r"nothing special|no special",
            re.I,
        ),
    ),
    (Service.DANGEROUS_GOODS, re.compile(r"dangerous[\s-]goods|\bhazmat\b|\bDG\b", re.I)),
    (Service.HIGH_VALUE_SECURITY, re.compile(r"high[\s-]value|secure handling|security", re.I)),
    (
        Service.FRAGILE_HANDLING,
        re.compile(r"fragile|careful(?:ly)?[\s-]handl\w*|handled? with care|handling with care", re.I),
    ),
    (Service.OVERSIZED_CARGO, re.compile(r"oversized|out[\s-]of[\s-]gauge|outsized", re.I)),
    (
        Service.TEMPERATURE_CONTROLLED_2_8C,
        re.compile(r"2\s*-\s*8\s*(?:°\s*)?C|cold[\s-]chain|refrigerat|temperature[\s-]controlled", re.I),
    ),
]

# Clauses that carry no requirement: greetings, sign-offs, and polite asks.
BOILERPLATE = re.compile(
    r"^(hi|hello|hey|dear)\b.*|^thanks?\b.*|^thank you\b.*|^regards\b.*|^best\b.*|^cheers\b.*|"
    r"^can you confirm\b.*|^please confirm\b.*|^let me know\b.*|^please include this in the quote\b.*|"
    r"^subject:.*|^quick note on\b.*|^for the [A-Z]{3}[-–][A-Z]{3} quote\b.*|^[A-Z][a-z]+$",
    re.I,
)
# Words that signal a request that must be explained by a known phrase.
CUES = re.compile(
    r"\b(need|needs|needed|require|required|requires|must|please|arrange|ensure|keep|handle|"
    r"handling|capab|special|careful|care|cool|cold|warm|heat|hazard|valuable|secure|heavy|large|"
    r"big|temperature)\w*",
    re.I,
)
NEGATION = re.compile(r"\b(no|not|without|non|never|don't|do not|isn't|aren't)\b[\w\s-]{0,25}$", re.I)
HEDGE = re.compile(
    r"\b(maybe|might|possibly|perhaps|if possible|where possible|when possible|if feasible|ideally|preferred|"
    r"preferably|would like|nice to have|not sure|unsure|probably|or)\b|\?$",
    re.I,
)
# Words that point at a service. Left over in a clause after the known phrases are taken out, they mean the
# clause asks for something the rules did not explain (e.g. "dangerous goods, keep cool").
SERVICE_CUES = re.compile(
    r"\b(care|careful|cool|cold|chill|frozen|warm|heat|hazard|valuable|secure|heavy|large|big|temperature|fragile)\w*",
    re.I,
)


@dataclass
class KeywordResult:
    decided: bool
    services: list[Service] = field(default_factory=list)
    evidence: list[dict] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    reasoning: str = ""
    # Every service the text names (hedged ones too), so a reviewer starts with all of them ticked.
    candidates: list[Service] = field(default_factory=list)


# A dash splits only with whitespace on both sides. It is matched as the dash alone, with one-character
# lookarounds, so a long whitespace run cannot cause backtracking. The spaces stay in the pieces and are
# stripped below.
_CLAUSE_SPLIT = re.compile(r"[.;!\n]+|,\s*(?=(?:so|and|but|including|please|with|as well as)\b)|(?<=\s)[—–](?=\s)")


def _clauses(text: str) -> list[str]:
    text = text.replace("\\n", "\n")
    parts = (p.strip().strip(" ,:") for p in _CLAUSE_SPLIT.split(text))
    return [p for p in parts if p]


def apply_keyword_rules(text: str, source_id: str) -> KeywordResult:
    if not text.strip():
        return KeywordResult(
            True, [Service.STANDARD_GENERAL_CARGO], [], [], "No requirement text, so standard general cargo applies."
        )
    services: list[Service] = []
    candidates: list[Service] = []
    evidence: list[dict] = []
    unresolved: list[str] = []
    for clause in _clauses(text):
        hits = []
        for service, rx in PATTERNS:
            for m in rx.finditer(clause):
                before = clause[: m.start()]
                is_standard_phrase = service == Service.STANDARD_GENERAL_CARGO
                if NEGATION.search(before) and not is_standard_phrase:
                    unresolved.append(clause)  # "no dangerous goods" etc.: let the LLM read it
                    continue
                hits.append((service, m))
        for service, _m in hits:
            if service not in candidates:
                candidates.append(service)
        if hits:
            leftover = clause
            for _s, m in hits:
                leftover = leftover.replace(m.group(0), " ")
            if SERVICE_CUES.search(leftover) and not BOILERPLATE.match(clause):
                unresolved.append(clause)  # names a service and something else the rules can't place
            if HEDGE.search(clause) and not BOILERPLATE.match(clause):
                unresolved.append(clause)
                continue
            for service, m in hits:
                if service not in services:
                    services.append(service)
                start = text.find(m.group(0))
                evidence.append(
                    {
                        "source_id": source_id,
                        "quote": m.group(0),
                        "start": start if start >= 0 else None,
                        "end": start + len(m.group(0)) if start >= 0 else None,
                    }
                )
        elif not BOILERPLATE.match(clause) and CUES.search(clause):
            unresolved.append(clause)
    if Service.STANDARD_GENERAL_CARGO in services and len(services) > 1:
        unresolved.append("standard cargo stated together with special services")
    if unresolved or not services:
        return KeywordResult(
            False,
            services,
            evidence,
            unresolved,
            "Keyword rules could not explain: " + " | ".join(unresolved)
            if unresolved
            else "No known requirement phrase found.",
            candidates,
        )
    names = ", ".join(s.value for s in services)
    return KeywordResult(
        True, services, evidence, [], f"Keyword rules matched every request in the note: {names}.", candidates
    )
