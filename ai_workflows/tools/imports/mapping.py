"""Deterministic header matching (design §6.2 steps 2 and 4). The LLM handles leftovers elsewhere."""

import re
from dataclasses import dataclass, field

from models.domain.enums import ImportDataset, MappingMethod
from models.imports.rows import CANONICAL_FIELDS, REQUIRED_FIELDS

_FILLER = {
    "the",
    "of",
    "in",
    "a",
    "an",
    "to",
    "airport",
    "airports",
    "code",
    "iata",
    "days",
    "day",
    "d",
    "per",
    "no",
    "number",
    "num",
    "#",
    "usd",
    "amount",
    "value",
}

ALIASES: dict[str, set[str]] = {
    "origin": {
        "origin",
        "from",
        "orig",
        "origin station",
        "departure",
        "dep",
        "pol",
        "source",
        "origin city",
        "from station",
        "load point",
    },
    "destination": {
        "destination",
        "to",
        "dest",
        "destination station",
        "arrival",
        "arr",
        "pod",
        "to station",
        "destination city",
        "discharge point",
    },
    "tons": {
        "tons",
        "tons freight",
        "tonnes",
        "tonnage",
        "weight",
        "weight tons",
        "metric tons",
        "volume tons",
        "freight tons",
        "volume",
        "tons shipped",
        "weight tonnes",
        "chargeable weight",
    },
    "max_transit_days": {
        "maximum transit time",
        "max transit time",
        "max transit",
        "transit time max",
        "maximum transit",
        "max tt",
        "sla",
        "transit sla",
        "max lead time",
        "lead time",
        "maximum days",
        "max days",
        "transit limit",
        "required transit time",
    },
    "requirements_text": {
        "shipper email special requirements",
        "special requirements",
        "requirements",
        "special handling",
        "notes",
        "comments",
        "remarks",
        "shipper email",
        "email",
        "requirements text",
        "special instructions",
        "instructions",
        "handling requirements",
    },
    "transit_days": {"transit time", "transit", "tt", "duration", "flight time", "transit duration"},
    "services": {
        "available special requirements",
        "special requirements",
        "services",
        "available services",
        "capabilities",
        "special services",
        "handling capabilities",
        "available handling",
    },
    "lane_reference": {"lane reference", "lane ref", "reference", "ref", "lane", "lane id", "lane code"},
    "price_per_ton": {
        "price per ton",
        "price ton",
        "rate",
        "rate per ton",
        "price",
        "usd ton",
        "rate ton",
        "all in rate",
        "all in price",
        "price per tonne",
        "rate per tonne",
    },
    "currency": {"currency", "ccy", "cur"},
}


def normalize_header(header: str) -> str:
    h = header.lower().replace("_", " ")
    h = re.sub(r"\(.*?\)", " ", h)  # "Origin (airport)" -> "origin"
    h = re.sub(r"[^a-z0-9# ]+", " ", h)
    all_words = h.split()
    words = [w for w in all_words if w not in _FILLER]
    return " ".join(words or all_words)  # "To" alone must stay "to"


@dataclass
class HeaderMatch:
    mapping: dict[str, str | None] = field(default_factory=dict)  # header -> canonical field
    methods: dict[str, str] = field(default_factory=dict)
    confidence: dict[str, float] = field(default_factory=dict)
    reasoning: dict[str, str] = field(default_factory=dict)
    unmatched: list[str] = field(default_factory=list)


def match_headers(headers: list[str], dataset: ImportDataset) -> HeaderMatch:
    fields = CANONICAL_FIELDS[dataset]
    result = HeaderMatch()
    taken: set[str] = set()
    for header in headers:
        norm = normalize_header(header)
        chosen: tuple[str, MappingMethod] | None = None
        for fld in fields:
            if fld in taken:
                continue
            if norm == fld.replace("_", " ") or header.strip().lower() == fld:
                chosen = (fld, MappingMethod.EXACT)
                break
            if norm in ALIASES.get(fld, set()):
                chosen = (fld, MappingMethod.ALIAS)
                break
        if chosen:
            fld, method = chosen
            taken.add(fld)
            result.mapping[header] = fld
            result.methods[header] = method.value
            result.confidence[header] = 1.0
            result.reasoning[header] = f"Normalized header '{norm}' is a known {method.value} name for '{fld}'."
        else:
            result.unmatched.append(header)
    return result


def mapping_problems(
    mapping: dict[str, str | None], confidence: dict[str, float], threshold: float, dataset: ImportDataset
) -> list[str]:
    """Design §6.2 step 4: confident, no field mapped twice, required fields present."""
    problems: list[str] = []
    used: dict[str, str] = {}
    for header, fld in mapping.items():
        if fld is None:
            continue
        if fld in used:
            problems.append(f"'{fld}' is mapped from both '{used[fld]}' and '{header}'.")
        used[fld] = header
        if confidence.get(header, 0.0) < threshold:
            problems.append(
                f"'{header}' → '{fld}' has confidence {confidence.get(header, 0):.2f}, below {threshold:.2f}."
            )
    for req in REQUIRED_FIELDS[dataset]:
        if req not in used:
            problems.append(f"Required field '{req}' has no column.")
    return problems
