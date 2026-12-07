"""triage_email: label one stored inbound email (design §8.4) and record the result.

Writes an email_triage row (with the threshold in force), a review_item when a human is needed,
the agent_step audit row, and an inbox change event.
"""

from sqlmodel import select

from ai_workflows.llm.client import structured_call
from ai_workflows.observability import events
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import (
    blocked_senders,
    known_references,
    one,
    open_proposals_by_sender,
    sent_message_refs,
)
from ai_workflows.tools.imports.documents import request_text
from ai_workflows.tools.references.codes import rfp_root
from ai_workflows.tools.triage.pipeline import TriageContext, TriageOutcome, triage
from models.config.settings import get_settings
from models.db.tables import EmailAttachment, EmailMessage, EmailTriageRow, Reference, ReviewItem, Rfp
from models.domain.email import AttachmentData, InboundEmail
from models.domain.enums import EmailLabel, ReviewReason, StepStatus, TriageMethod
from models.llm.outputs import EmailTriage


def to_domain(row: EmailMessage, attachments: list[EmailAttachment]) -> InboundEmail:
    from pathlib import Path

    return InboundEmail(
        message_id=row.message_id,
        in_reply_to=row.in_reply_to,
        references=row.references,
        from_address=row.from_address,
        from_name=row.from_name,
        to_address=row.to_address,
        subject=row.subject,
        body_text=row.body_text,
        raw_headers=row.raw_headers,
        received_at=row.received_at,
        attachments=[
            AttachmentData(
                file_name=a.file_name, content_type=a.content_type or "", content=Path(a.stored_path).read_bytes()
            )
            for a in attachments
        ],
        spf=row.spf,
        dkim=row.dkim,
        dmarc=row.dmarc,
        spam_verdict=row.spam_verdict,
    )


def thread_for_refs(refs: list[str]) -> str | None:
    """The RFP thread (rfp_ref) that a set of references belongs to."""
    if not refs:
        return None
    with session_scope() as s:
        for ref in refs:
            row = s.exec(select(Reference).where(Reference.ref == ref)).first()
            if row and row.rfp_id:
                rfp = s.get(Rfp, row.rfp_id)
                return rfp.rfp_ref if rfp else None
    return rfp_root(refs[0]) if refs[0].startswith("RFP-") else None


def oversized_attachments(atts: list[EmailAttachment], limit: int) -> list[tuple[str, int]]:
    """(file name, size in bytes) of each stored attachment over the size limit."""
    from pathlib import Path

    sizes = [(a.file_name, Path(a.stored_path).stat().st_size) for a in atts if Path(a.stored_path).exists()]
    return [(name, size) for name, size in sizes if size > limit]


def triage_email(email_id: int) -> TriageOutcome:
    settings = get_settings()
    threshold = settings.triage_min_confidence
    with session_scope() as s:
        row = one(s, EmailMessage, email_id)
        atts = s.exec(select(EmailAttachment).where(EmailAttachment.email_message_id == email_id)).all()
        too_big = oversized_attachments(list(atts), settings.max_file_bytes)
    if too_big:
        # Held for a person: nothing is read or sent to the LLM. Labelling it (e.g. as an RFP) processes it.
        files = ", ".join(f"{name} ({size / 1024 / 1024:.1f} MB)" for name, size in too_big)
        outcome = TriageOutcome(
            label=EmailLabel.NEEDS_REVIEW,
            method=TriageMethod.DETERMINISTIC,
            rule="attachment_too_large",
            reasoning=f"Attachment over the {settings.max_file_mb:g} MB limit: {files}. Held for review; "
            "label the email (e.g. RFP) to process it with the attachment.",
            threshold=threshold,
            review_reason=ReviewReason.ATTACHMENT_TOO_LARGE,
        )
        save_triage(email_id, outcome, decided_by="agent")
        return outcome
    with session_scope() as s:
        row = one(s, EmailMessage, email_id)
        atts = s.exec(select(EmailAttachment).where(EmailAttachment.email_message_id == email_id)).all()
        email = to_domain(row, list(atts))
        ctx = TriageContext(
            known_references(s), sent_message_refs(s), blocked_senders(s), threshold, open_proposals_by_sender(s)
        )

    def llm(e: InboundEmail):
        res = structured_call(
            "email_triage",
            EmailTriage,
            {
                "message_id": e.message_id,
                "from_header": f"{e.from_name or ''} <{e.from_address}>",
                "subject": e.subject,
                "attachments": ", ".join(a.file_name for a in e.attachments) or "none",
                # The body plus the text of any attached letter (.txt, .docx, .pdf): an RFP may be written there.
                "body": request_text(e.body_text, [(a.file_name, a.content) for a in e.attachments])[:8000],
            },
            node="triage_email",
            action="llm_triage",
            source_ref=f"email:{e.message_id}",
            threshold=threshold,
            thread_ref="inbox",
            email_message_id=email_id,
        )
        return res.output, res.accepted, res.error

    outcome = triage(email, ctx, llm)
    save_triage(email_id, outcome, decided_by="agent")
    return outcome


def save_triage(email_id: int, o: TriageOutcome, *, decided_by: str) -> None:
    thread = (
        thread_for_refs(o.matched_refs) if o.label in (EmailLabel.PRICING_REPLY, EmailLabel.SHIPPER_REPLY) else None
    )
    with session_scope() as s:
        for old in s.exec(
            select(EmailTriageRow).where(EmailTriageRow.email_message_id == email_id, EmailTriageRow.is_current == True)
        ).all():
            old.is_current = False
        s.add(
            EmailTriageRow(
                email_message_id=email_id,
                label=o.label,
                method=o.method,
                rule=o.rule,
                confidence=o.confidence,
                threshold_used=o.threshold,
                reasoning=o.reasoning,
                evidence=o.evidence,
                review_reason=o.review_reason,
                linked_reference=", ".join(o.matched_refs) or None,
                decided_by=decided_by,
            )
        )
        row = one(s, EmailMessage, email_id)
        row.current_label = o.label
        row.linked_refs = o.matched_refs
        if thread:
            row.thread_ref = thread
        if o.label == EmailLabel.NEEDS_REVIEW and o.review_reason:
            s.add(ReviewItem(email_message_id=email_id, reason=o.review_reason, detail=o.reasoning))
        if o.label == EmailLabel.OTHER:
            row.processed = True  # shown to a human; never answered automatically
        mid = row.message_id
    if o.method != "llm":  # the LLM call recorded its own step
        record_step(
            "triage_email",
            f"label:{o.label}",
            source_ref=f"email:{mid}",
            thread_ref=thread or "inbox",
            email_message_id=email_id,
            reasoning=o.reasoning,
            evidence=o.evidence,
            confidence=o.confidence,
            threshold=o.threshold,
            status=StepStatus.WAITING_FOR_HUMAN if o.label == EmailLabel.NEEDS_REVIEW else StepStatus.DONE,
            output={
                "label": o.label,
                "rule": o.rule,
                "method": o.method,
                "refs": o.matched_refs,
                "review_reason": o.review_reason,
            },
        )
    elif o.label == EmailLabel.NEEDS_REVIEW:
        record_step(
            "triage_email",
            "needs_review",
            source_ref=f"email:{mid}",
            thread_ref="inbox",
            email_message_id=email_id,
            reasoning=o.reasoning,
            confidence=o.confidence,
            threshold=o.threshold,
            status=StepStatus.WAITING_FOR_HUMAN,
            output={"label": o.label, "review_reason": o.review_reason, "llm_label": o.llm_label},
        )
    events.publish(
        "inbox",
        {
            "type": "inbox_change",
            "change": {"email_message_id": email_id, "message_id": mid, "label": o.label, "change": "triaged"},
        },
    )
