"""Deterministic sender matching and authentication signals (design §8.10, §8.11)."""

from dataclasses import dataclass, field

from models.domain.enums import ShipperStatus

# Free mail domains never produce a "known domain" suggestion: two Yahoo or Gmail users aren't the same company.
FREE_MAIL = {
    "gmail.com",
    "googlemail.com",
    "outlook.com",
    "hotmail.com",
    "yahoo.com",
    "ymail.com",
    "rocketmail.com",
    "yahoo.co.uk",
    "yahoo.ca",
    "icloud.com",
    "live.com",
    "aol.com",
    "proton.me",
    "protonmail.com",
}


@dataclass
class SenderMatch:
    kind: str  # approved | blocked | domain_suggestion | pending | unknown
    reasoning: str
    shipper_id: int | None = None
    suggested_shipper_id: int | None = None
    suggested_shipper_name: str | None = None
    warnings: list[str] = field(default_factory=list)

    @staticmethod
    def warnings_for(spf: str | None, dkim: str | None, dmarc: str | None, spam: str | None) -> list[str]:
        out = []
        for name, v in (("SPF", spf), ("DKIM", dkim), ("DMARC", dmarc)):
            if v != "pass":
                out.append(f"{name} {v or 'missing'}")
        if spam:
            out.append(f"Spam verdict: {spam}")
        return out


# address -> (match_source, shipper status, shipper id, shipper name)
Directory = dict[str, tuple[str, str, int, str]]


def match_sender(sender: str, directory: Directory) -> SenderMatch:
    sender = sender.lower()
    if sender in directory:
        source, status, sid, name = directory[sender]
        if status == ShipperStatus.BLOCKED:
            return SenderMatch("blocked", f"{sender} belongs to blocked shipper '{name}'; logged only.", sid)
        if status == ShipperStatus.ACTIVE and source in ("approved", "linked"):
            return SenderMatch("approved", f"Exact match: {sender} is an approved address of '{name}'.", sid)
        return SenderMatch("pending", f"{sender} is known but not approved yet ('{name}', {status}).", sid)
    domain = sender.split("@")[-1]
    if domain not in FREE_MAIL:
        for addr, (_source, status, sid, name) in directory.items():
            if addr.endswith("@" + domain) and status == ShipperStatus.ACTIVE:
                return SenderMatch(
                    "domain_suggestion",
                    f"New address on the known domain {domain} of '{name}'. Suggestion only; a "
                    f"human must confirm before the address is added (A21).",
                    suggested_shipper_id=sid,
                    suggested_shipper_name=name,
                )
    return SenderMatch("unknown", f"{sender} matches no shipper; created a pending shipper for review.")
