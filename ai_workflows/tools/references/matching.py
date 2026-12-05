"""Deterministic reference matching (design §8.4 steps 1-2, §8.5, D10).

Pure functions: the caller supplies the known references and the Message-IDs we sent.
"""

from dataclasses import dataclass, field

from ai_workflows.tools.references.codes import find_references, rfp_root
from models.domain.enums import EmailLabel, ReferenceKind, ReviewReason


@dataclass(frozen=True)
class KnownReference:
    ref: str
    kind: ReferenceKind
    expected_sender: str | None
    pricing_sender: str | None = None  # set on an RFP reference once its pricing request was sent


@dataclass
class MatchResult:
    label: EmailLabel | None  # None: references didn't decide; continue with the next triage step
    rule: str
    reasoning: str
    matched_refs: list[str] = field(default_factory=list)
    review_reason: ReviewReason | None = None
    evidence: list[dict] = field(default_factory=list)


def _label_for(kind: ReferenceKind) -> EmailLabel:
    return EmailLabel.PRICING_REPLY if kind == ReferenceKind.LANE else EmailLabel.SHIPPER_REPLY


def _same(a: str | None, b: str | None) -> bool:
    return bool(a and b and a.strip().lower() == b.strip().lower())


def _evidence(source_id: str, text: str, ref: str, where: str) -> dict:
    i = text.upper().find(ref)
    return {
        "source_id": source_id,
        "quote": ref,
        "start": i if i >= 0 else None,
        "end": i + len(ref) if i >= 0 else None,
        "cell": where,
    }


def match_by_reference(
    *, message_id: str, sender: str, subject: str, body: str, ref_header: str | None, known: dict[str, KnownReference]
) -> MatchResult:
    """Step 1: reference codes in the subject, X-RFP-Ref header, and body footer."""
    refs = find_references(subject, ref_header, body)
    if not refs:
        return MatchResult(None, "no_reference", "No reference code in the subject, header, or body.")

    evidence = []
    for r in refs:
        where = (
            "subject" if r in subject.upper() else ("X-RFP-Ref" if ref_header and r in ref_header.upper() else "body")
        )
        evidence.append(_evidence(message_id, subject if where == "subject" else body, r, where))

    roots = {rfp_root(r) for r in refs}
    if len(roots) > 1:
        return MatchResult(
            EmailLabel.NEEDS_REVIEW,
            "multiple_references",
            f"Email carries references for more than one RFP or proposal: {', '.join(sorted(roots))}.",
            refs,
            ReviewReason.MULTIPLE_REFERENCES,
            evidence,
        )

    known_refs = [known[r] for r in refs if r in known]
    if not known_refs:
        return MatchResult(
            EmailLabel.NEEDS_REVIEW,
            "unknown_reference",
            f"Reference {', '.join(refs)} matches nothing the app sent.",
            refs,
            ReviewReason.UNKNOWN_REFERENCE,
            evidence,
        )

    # Prefer the most specific reference: a lane or proposal over the bare RFP code.
    specific = [k for k in known_refs if k.kind in (ReferenceKind.LANE, ReferenceKind.PROPOSAL)]
    if not specific:
        rfp = known_refs[0]
        if rfp.pricing_sender and _same(rfp.pricing_sender, sender):
            return MatchResult(
                EmailLabel.PRICING_REPLY,
                "rfp_reference_from_pricing",
                f"RFP reference {rfp.ref} from the pricing address {sender}; pricing was requested "
                f"for this RFP, so lanes are matched from the reply text.",
                [rfp.ref],
                None,
                evidence,
            )
        return MatchResult(
            EmailLabel.NEEDS_REVIEW,
            "rfp_reference_only",
            f"Only the RFP reference {known_refs[0].ref} is present; no lane or proposal reference.",
            refs,
            ReviewReason.NO_REFERENCE,
            evidence,
        )

    mismatched = [k for k in specific if not _same(k.expected_sender, sender)]
    if mismatched:
        k = mismatched[0]
        return MatchResult(
            EmailLabel.NEEDS_REVIEW,
            "reference_sender_mismatch",
            f"Reference {k.ref} is expected from {k.expected_sender or 'an approved address'}, "
            f"but this email is from {sender}. A reference alone never links an email (D10).",
            refs,
            ReviewReason.REFERENCE_SENDER_MISMATCH,
            evidence,
        )

    kinds = {k.kind for k in specific}
    if len(kinds) > 1:
        return MatchResult(
            EmailLabel.NEEDS_REVIEW,
            "multiple_references",
            "Email carries both lane and proposal references.",
            refs,
            ReviewReason.MULTIPLE_REFERENCES,
            evidence,
        )
    kind = kinds.pop()
    return MatchResult(
        _label_for(kind),
        "reference_match",
        f"Reference {', '.join(k.ref for k in specific)} found and the sender {sender} is the expected address.",
        [k.ref for k in specific],
        None,
        evidence,
    )


def match_by_thread(
    *, sender: str, in_reply_to: str | None, references: str | None, sent_ids: dict[str, KnownReference]
) -> MatchResult:
    """Step 2: In-Reply-To / References header against Message-IDs we sent."""
    candidates = [in_reply_to] if in_reply_to else []
    candidates += (references or "").split()
    for mid in candidates:
        k = sent_ids.get(mid.strip())
        if k is None:
            continue
        if not _same(k.expected_sender, sender):
            return MatchResult(
                EmailLabel.NEEDS_REVIEW,
                "thread_sender_mismatch",
                f"Replies to our message for {k.ref}, but comes from {sender}, not {k.expected_sender}.",
                [k.ref],
                ReviewReason.REFERENCE_SENDER_MISMATCH,
                [{"source_id": mid, "quote": mid, "cell": "In-Reply-To"}],
            )
        return MatchResult(
            _label_for(k.kind),
            "thread_match",
            f"No reference in the text, but the email replies to our message for {k.ref} "
            f"and comes from the expected sender.",
            [k.ref],
            None,
            [{"source_id": mid, "quote": mid, "cell": "In-Reply-To"}],
        )
    return MatchResult(None, "no_thread_match", "Does not reply to any message we sent.")
