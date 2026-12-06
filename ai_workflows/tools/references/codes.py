"""Reference codes (A23): RFP-XXXX, lane RFP-XXXX-L03, proposal PRP-XXXX."""

import re
import secrets
from collections.abc import Callable

# No 0/O/1/I/L so codes survive being read aloud or retyped.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"

REF_RE = re.compile(r"\b(RFP-[A-Z0-9]{4}-L\d{2,3}|RFP-[A-Z0-9]{4}|PRP-[A-Z0-9]{4})\b", re.I)


def _rand(n: int = 4) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(n))


def new_rfp_ref(exists: Callable[[str], bool]) -> str:
    while True:
        ref = f"RFP-{_rand()}"
        if not exists(ref):
            return ref


def lane_ref(rfp_ref: str, seq: int) -> str:
    return f"{rfp_ref}-L{seq:02d}" if seq < 100 else f"{rfp_ref}-L{seq}"


def new_proposal_ref(exists: Callable[[str], bool]) -> str:
    while True:
        ref = f"PRP-{_rand()}"
        if not exists(ref):
            return ref


def rfp_root(ref: str) -> str:
    """The RFP or proposal a code belongs to: RFP-7Q2K-L03 -> RFP-7Q2K."""
    ref = ref.upper()
    return ref.rsplit("-L", 1)[0] if ref.startswith("RFP-") and "-L" in ref else ref


def find_references(*texts: str | None) -> list[str]:
    """Every distinct reference code in the given texts, in order of first appearance."""
    seen: dict[str, None] = {}
    for t in texts:
        for m in REF_RE.finditer(t or ""):
            seen.setdefault(m.group(1).upper(), None)
    return list(seen)


def mentions_reference(ref: str, *texts: str | None) -> bool:
    """True if a known reference is written in the texts, allowing how people retype it: any case, spaces
    around the dash, another dash character, or no dash ("PRP - 3dp4", "PRP–3DP4", "PRP3DP4" all count).

    Only for checking one *known* code. Finding unknown codes stays strict (REF_RE), so ordinary text like
    "RFP - Team update" is never mistaken for a reference.
    """
    parts = ref.upper().split("-")
    sep = r"\s*[-\u2010-\u2015_]?\s*"
    pattern = re.compile(r"(?<![A-Z0-9])" + sep.join(map(re.escape, parts)) + r"(?![A-Z0-9])", re.I)
    return any(pattern.search(t or "") for t in texts)


def footer(ref: str) -> str:
    return (
        f"\n\n--\nReference: {ref}\n"
        "To respond, either reply to this same email, or if you write a new email, "
        f"keep the reference {ref} in its subject line."
    )


def subject_with_ref(ref: str, subject: str) -> str:
    return f"[{ref}] {subject}"
