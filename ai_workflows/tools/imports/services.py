"""Deterministic mapping of service names in transit tables to the fixed Service enum."""

import re

from models.domain.enums import Service

_SERVICE_PATTERNS: list[tuple[re.Pattern[str], Service]] = [
    (re.compile(r"fragile"), Service.FRAGILE_HANDLING),
    (re.compile(r"dangerous|hazmat|\bdg\b"), Service.DANGEROUS_GOODS),
    (re.compile(r"high[\s-]*value|secur"), Service.HIGH_VALUE_SECURITY),
    (re.compile(r"oversi[sz]e|out[\s-]*of[\s-]*gauge"), Service.OVERSIZED_CARGO),
    (re.compile(r"temperature|2\s*-\s*8|cold[\s-]*chain|refrigerat|reefer"), Service.TEMPERATURE_CONTROLLED_2_8C),
    (re.compile(r"standard|general cargo"), Service.STANDARD_GENERAL_CARGO),
]


def parse_service_name(name: str) -> Service | None:
    n = name.strip().lower()
    if not n:
        return None
    for enum in Service:
        if n == enum.value.lower():
            return enum
    for pattern, service in _SERVICE_PATTERNS:
        if pattern.search(n):
            return service
    return None


def parse_service_list(text: str | None) -> tuple[list[Service], list[str]]:
    """Split a delimited service list. Returns (services, unrecognized names)."""
    if text is None:
        return [], []
    services: list[Service] = []
    unknown: list[str] = []
    for part in re.split(r"[;,|/\n]+", str(text)):
        part = part.strip()
        if not part or part.lower() in {"nan", "none", "-", "n/a"}:
            continue
        s = parse_service_name(part)
        if s is None:
            unknown.append(part)
        elif s not in services:
            services.append(s)
    return services, unknown
