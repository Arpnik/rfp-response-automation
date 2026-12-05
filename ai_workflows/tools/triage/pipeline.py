"""Inbox triage in the design's order (§8.4): reference -> threading -> rules -> LLM."""

from collections.abc import Callable
from dataclasses import dataclass, field

from ai_workflows.integrations.email.config import REFERENCE_HEADER
from ai_workflows.tools.references.matching import KnownReference, match_by_reference, match_by_thread
from ai_workflows.tools.triage.rules import apply_rules
from models.domain.email import InboundEmail
from models.domain.enums import EmailLabel, ReviewReason, TriageMethod
from models.llm.outputs import EmailTriage

LLM_LABELS = {
    "rfp_candidate": EmailLabel.RFP,
    "pricing_reply": EmailLabel.PRICING_REPLY,
    "shipper_reply": EmailLabel.SHIPPER_REPLY,
    "other": EmailLabel.OTHER,
}


@dataclass
class TriageContext:
    known_refs: dict[str, KnownReference]
    sent_ids: dict[str, KnownReference]
    blocked_senders: set[str]
    threshold: float
    # approved shipper address -> proposal references that were sent and await a decision
    open_proposals_by_sender: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class TriageOutcome:
    label: EmailLabel
    method: TriageMethod
    rule: str
    reasoning: str
    threshold: float
    confidence: float | None = None
    evidence: list[dict] = field(default_factory=list)
    review_reason: ReviewReason | None = None
    matched_refs: list[str] = field(default_factory=list)
    lane_attachment: str | None = None
    llm_label: str | None = None  # what the LLM proposed, even when below threshold


# (email) -> (EmailTriage | None, accepted, error)
LlmTriage = Callable[[InboundEmail], tuple[EmailTriage | None, bool, str | None]]


def triage(email: InboundEmail, ctx: TriageContext, llm: LlmTriage) -> TriageOutcome:
    t = ctx.threshold
    det = TriageMethod.DETERMINISTIC

    # 1. Reference codes, with the expected-sender rule (D10).
    ref = match_by_reference(
        message_id=email.message_id,
        sender=email.from_address,
        subject=email.subject,
        body=email.body_text,
        ref_header=email.raw_headers.get(REFERENCE_HEADER),
        known=ctx.known_refs,
    )
    if ref.label is not None:
        return TriageOutcome(
            ref.label, det, ref.rule, ref.reasoning, t, 1.0, ref.evidence, ref.review_reason, ref.matched_refs
        )

    # 2. Threading headers against Message-IDs we sent.
    th = match_by_thread(
        sender=email.from_address, in_reply_to=email.in_reply_to, references=email.references, sent_ids=ctx.sent_ids
    )
    if th.label is not None:
        return TriageOutcome(
            th.label, det, th.rule, th.reasoning, t, 1.0, th.evidence, th.review_reason, th.matched_refs
        )

    # 3. Sender and shape rules.
    rule = apply_rules(
        message_id=email.message_id,
        subject=email.subject,
        body=email.body_text,
        attachments=email.attachments,
        sender_blocked=email.from_address.lower() in ctx.blocked_senders,
    )
    if rule is not None:
        return TriageOutcome(
            rule.label, det, rule.rule, rule.reasoning, t, 1.0, rule.evidence, lane_attachment=rule.lane_attachment
        )

    # 3b. An approved shipper with exactly one open proposal: link the reply, reference missing (§8.6).
    open_refs = ctx.open_proposals_by_sender.get(email.from_address.lower(), [])
    if len(open_refs) == 1:
        return TriageOutcome(
            EmailLabel.SHIPPER_REPLY,
            det,
            "shipper_open_proposal",
            f"No reference, but {email.from_address} is an approved shipper address with one open "
            f"proposal ({open_refs[0]}). Linked so the reply classifier can request clarification.",
            t,
            1.0,
            [{"source_id": email.message_id, "quote": email.from_address, "cell": "From"}],
            matched_refs=open_refs,
        )

    # 4. LLM, with the confidence threshold.
    out, accepted, error = llm(email)
    if out is None:
        return TriageOutcome(
            EmailLabel.NEEDS_REVIEW,
            TriageMethod.LLM,
            "llm_failed",
            f"LLM triage failed; a human must label this email. {error or ''}".strip(),
            t,
            review_reason=ReviewReason.LLM_FAILED,
        )
    evidence = [e.model_dump() for e in out.evidence]
    label = LLM_LABELS[out.label]
    if not accepted:
        return TriageOutcome(
            EmailLabel.NEEDS_REVIEW,
            TriageMethod.LLM,
            "low_confidence",
            f"LLM proposed '{out.label}' with confidence {out.confidence:.2f}, below the threshold "
            f"{t:.2f}. {out.reasoning}",
            t,
            out.confidence,
            evidence,
            ReviewReason.LOW_CONFIDENCE,
            llm_label=out.label,
        )
    # A pricing or shipper reply with no reference and no thread can never be linked automatically (§8.5).
    if label in (EmailLabel.PRICING_REPLY, EmailLabel.SHIPPER_REPLY):
        return TriageOutcome(
            EmailLabel.NEEDS_REVIEW,
            TriageMethod.LLM,
            "no_reference",
            f"LLM says this is a {out.label} ({out.confidence:.2f}), but it carries no reference and "
            f"replies to nothing we sent, so it cannot be linked automatically. {out.reasoning}",
            t,
            out.confidence,
            evidence,
            ReviewReason.NO_REFERENCE,
            llm_label=out.label,
        )
    return TriageOutcome(
        label, TriageMethod.LLM, "llm_label", out.reasoning, t, out.confidence, evidence, llm_label=out.label
    )
