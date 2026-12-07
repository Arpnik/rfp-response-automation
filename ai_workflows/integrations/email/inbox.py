"""Inbound email: store once, triage, link, and dispatch to the RFP graph (design §8.3-§8.5, §8.12)."""

import logging
from pathlib import Path

from sqlmodel import col, select

from ai_workflows.graphs.runner import WorkflowRunner
from ai_workflows.nodes.triage_email import save_triage, thread_for_refs, to_domain, triage_email
from ai_workflows.observability import events
from ai_workflows.observability.langfuse_client import emit_span, trace_run
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import now, one
from ai_workflows.tools.imports.documents import request_text
from ai_workflows.tools.imports.reader import table_problem
from ai_workflows.tools.imports.service import create_import, create_text_import, store_file
from ai_workflows.tools.references.codes import new_rfp_ref
from ai_workflows.tools.triage.pipeline import TriageOutcome
from ai_workflows.tools.triage.rules import find_lane_table
from models.db.tables import EmailAttachment, EmailMessage, Proposal, ReviewItem, Rfp
from models.domain.email import InboundEmail
from models.domain.enums import (
    Actor,
    EmailDirection,
    EmailLabel,
    ImportDataset,
    ImportSource,
    ProposalStatus,
    ReviewReason,
    ReviewStatus,
    RfpStatus,
    StepStatus,
    TriageMethod,
)

log = logging.getLogger(__name__)


def store_inbound(email: InboundEmail) -> int | None:
    """Store an inbound email once (§8.5 rule 5). Returns its id, or None if it was already stored."""
    with session_scope() as s:
        if s.exec(select(EmailMessage.id).where(EmailMessage.message_id == email.message_id)).first():
            return None
        raw_path = None
        if email.raw_source:
            raw_path, _ = store_file(email.raw_source, "message.eml", "raw_email")
        row = EmailMessage(
            message_id=email.message_id,
            in_reply_to=email.in_reply_to,
            references=email.references,
            from_address=email.from_address.lower(),
            from_name=email.from_name,
            to_address=email.to_address,
            subject=email.subject,
            body_text=email.body_text,
            raw_headers=email.raw_headers,
            raw_source_path=raw_path,
            received_at=email.received_at or now(),
            direction=EmailDirection.INBOUND,
            spf=email.spf,
            dkim=email.dkim,
            dmarc=email.dmarc,
            spam_verdict=email.spam_verdict,
        )
        s.add(row)
        s.flush()
        for a in email.attachments:
            path, h = store_file(a.content, a.file_name, "attachments")
            s.add(
                EmailAttachment(
                    email_message_id=row.id,
                    file_name=a.file_name,
                    content_type=a.content_type,
                    file_hash=h,
                    stored_path=path,
                )
            )
        email_id = row.id
    emit_span(
        "email.receive",
        metadata={
            "message_id": email.message_id,
            "from": email.from_address,
            "attachments": [a.file_name for a in email.attachments],
        },
    )
    events.publish(
        "inbox",
        {
            "type": "inbox_change",
            "change": {
                "email_message_id": email_id,
                "message_id": email.message_id,
                "label": None,
                "change": "received",
            },
        },
    )
    return email_id


def process_inbound(email: InboundEmail, runner: WorkflowRunner) -> int | None:
    email_id = store_inbound(email)
    if email_id is None:
        return None
    with trace_run("inbox.process", session_id=None, metadata={"message_id": email.message_id}):
        outcome = triage_email(email_id)
    dispatch(email_id, outcome.label, runner)
    return email_id


def dispatch(email_id: int, label: str, runner: WorkflowRunner) -> None:
    """Act on a label: start an RFP run, or queue a reply and resume its thread if it is waiting."""
    if label == EmailLabel.RFP:
        rfp_ref, rfp_id = create_rfp_from_email(email_id)
        runner.start(rfp_ref, rfp_id)
    elif label in (EmailLabel.PRICING_REPLY, EmailLabel.SHIPPER_REPLY):
        with session_scope() as s:
            thread = one(s, EmailMessage, email_id).thread_ref
        if thread:
            runner.resume_if_waiting(thread, label)


def create_rfp_from_email(email_id: int) -> tuple[str, int]:
    with session_scope() as s:
        row = one(s, EmailMessage, email_id)
        atts = list(s.exec(select(EmailAttachment).where(EmailAttachment.email_message_id == email_id)).all())
        email = to_domain(row, atts)
        rfp_ref = new_rfp_ref(lambda r: s.exec(select(Rfp).where(Rfp.rfp_ref == r)).first() is not None)
    import_job_id = None
    from_text = False
    # The body plus any attached written request (.txt, .docx, .pdf): where the special requirements are.
    text = request_text(email.body_text, [(a.file_name, a.content) for a in email.attachments])
    found = find_lane_table(email.attachments)
    if found:
        file_name, sheet = found
        content = next(a.content for a in email.attachments if a.file_name == file_name)
        job = create_import(
            content,
            file_name,
            ImportDataset.RFP_LANES,
            ImportSource.EMAIL_ATTACHMENT,
            source_ref=email.message_id,
            sheet=sheet,
            thread_ref=rfp_ref,
            email_message_id=email_id,
        )
        import_job_id = job.id
        with session_scope() as s:
            for a in s.exec(
                select(EmailAttachment).where(
                    EmailAttachment.email_message_id == email_id, EmailAttachment.file_name == file_name
                )
            ).all():
                a.import_job_id = job.id
    elif email.body_text.strip() and table_problem(email.body_text.encode(), "email_body.csv") is None:
        # A lane table typed into the email body (comma, tab, semicolon, or pipe separated).
        job = create_import(
            email.body_text.encode(),
            "email_body.csv",
            ImportDataset.RFP_LANES,
            ImportSource.EMAIL_ATTACHMENT,
            source_ref=email.message_id,
            thread_ref=rfp_ref,
            email_message_id=email_id,
        )
        import_job_id = job.id if job.row_count else None
    else:
        # No table anywhere: Claude reads the lanes from the text, or says it can't (a person then enters them).
        job = create_text_import(
            text.encode(),
            "email_request.txt",
            text,
            ImportSource.EMAIL_ATTACHMENT,
            source_ref=email.message_id,
            thread_ref=rfp_ref,
            email_message_id=email_id,
        )
        import_job_id, from_text = job.id, True
    with session_scope() as s:
        rfp = Rfp(
            rfp_ref=rfp_ref,
            sender_address=email.from_address.lower(),
            sender_name=email.from_name,
            subject=email.subject,
            raw_text=text,
            email_message_id=email_id,
            import_job_id=import_job_id,
            status=RfpStatus.RECEIVED,
        )
        s.add(rfp)
        s.flush()
        rfp_id = rfp.id
        row = one(s, EmailMessage, email_id)
        row.thread_ref = rfp_ref
        row.processed = True
    record_step(
        "ingest",
        "create_rfp",
        source_ref=f"email:{email.message_id}",
        thread_ref=rfp_ref,
        email_message_id=email_id,
        reasoning=f"New RFP {rfp_ref} from {email.from_address}"
        + (
            f"; lane table from '{found[0]}'."
            if found
            else "; no lane table, so Claude reads the lanes from the email text."
            if from_text
            else "; lanes read from the email body."
            if import_job_id
            else "; no lane table found."
        ),
    )
    return rfp_ref, rfp_id


def manual_triage(
    email_id: int,
    label: EmailLabel,
    reviewer: str,
    reference: str | None,
    runner: WorkflowRunner,
    notes: str | None = None,
) -> None:
    """A human labels an email and links it to a lane or proposal (§8.12). Processing then runs as usual."""
    if label in (EmailLabel.PRICING_REPLY, EmailLabel.SHIPPER_REPLY) and not reference:
        raise ValueError("Pick the lane, RFP, or proposal reference this reply belongs to.")
    outcome = TriageOutcome(
        label=label,
        method=TriageMethod.HUMAN,
        rule="manual",
        reasoning=notes or f"Labeled '{label}' by {reviewer}.",
        threshold=0.0,
        confidence=1.0,
        matched_refs=[reference.upper()] if reference else [],
    )
    with session_scope() as s:
        row = one(s, EmailMessage, email_id)
        row.processed = False
        if label in (EmailLabel.PRICING_REPLY, EmailLabel.SHIPPER_REPLY):
            row.thread_ref = thread_for_refs(outcome.matched_refs)
            if not row.thread_ref:
                raise ValueError(f"Reference {reference} is not linked to any RFP.")
        for item in s.exec(
            select(ReviewItem).where(ReviewItem.email_message_id == email_id, ReviewItem.status == ReviewStatus.OPEN)
        ).all():
            item.status = ReviewStatus.RESOLVED
            item.resolved_label = label
            item.resolved_by = reviewer
            item.resolved_at = now()
        mid = row.message_id
    save_triage(email_id, outcome, decided_by=reviewer)
    record_step(
        "triage_email",
        "human_label",
        actor=Actor.HUMAN,
        source_ref=f"human:{reviewer}",
        thread_ref="inbox",
        email_message_id=email_id,
        reasoning=outcome.reasoning + (f" Linked to {reference}." if reference else ""),
        output={"label": label, "reference": reference, "message_id": mid},
    )
    dispatch(email_id, label, runner)


def poll_once(reader, runner: WorkflowRunner) -> int:
    """Fetch new mail and process each message. Returns how many were new."""
    new = 0
    for email in reader.fetch_new():
        try:
            if process_inbound(email, runner) is not None:
                new += 1
        except Exception:
            log.exception("failed to process %s", email.message_id)
            record_step(
                "poller",
                "process_error",
                actor=Actor.SYSTEM,
                source_ref=f"email:{email.message_id}",
                thread_ref="inbox",
                reasoning="Processing failed; the email stays in the inbox for review.",
                status=StepStatus.ERROR,
            )
    return new


def reopen_unlinked_review(email_id: int, reason: ReviewReason, detail: str) -> None:
    with session_scope() as s:
        s.add(ReviewItem(email_message_id=email_id, reason=reason, detail=detail))


def attachment_path(attachment_id: int) -> Path:
    with session_scope() as s:
        return Path(one(s, EmailAttachment, attachment_id).stored_path)


class ReprocessRefused(ValueError):
    """The email can't be read again now; the message says why and what to do instead."""


def reprocess_blocker(email_id: int, runner: WorkflowRunner) -> str | None:
    """Why this reply can't be reprocessed right now, or None if it can. Changes nothing (for the UI)."""
    try:
        check_reprocess(email_id, runner)
    except ReprocessRefused as e:
        return str(e)
    return None


def reprocess_email(email_id: int, reviewer: str, runner: WorkflowRunner) -> tuple[str, str, bool]:
    """Queue an already-handled pricing or shipper reply to be read again, with the current prompts."""
    rfp_ref, label, runs_now = check_reprocess(email_id, runner)
    with session_scope() as s:
        one(s, EmailMessage, email_id).processed = False
    record_step(
        "triage_email",
        "human_reprocess",
        actor=Actor.HUMAN,
        source_ref=f"human:{reviewer}",
        thread_ref=rfp_ref,
        email_message_id=email_id,
        reasoning=f"{reviewer} asked for this {label.replace('_', ' ')} to be read again.",
    )
    return rfp_ref, label, runs_now


def check_reprocess(email_id: int, runner: WorkflowRunner) -> tuple[str, str, bool]:
    """Returns (rfp_ref, label, runs_now) if the reply may be read again.

    Raises ReprocessRefused when re-reading could do harm: new-RFP emails (a second RFP), replies to a
    proposal that is already decided, pricing replies after the run stopped waiting for prices, and an
    email the run is still holding at a checkpoint (finishing that checkpoint would mark it handled again
    and the re-read would be lost).
    """
    with session_scope() as s:
        row = one(s, EmailMessage, email_id)
        label, rfp_ref, processed = row.current_label, row.thread_ref, row.processed
        if row.direction != EmailDirection.INBOUND:
            raise ReprocessRefused("Only received emails can be reprocessed.")
        if label not in (EmailLabel.PRICING_REPLY, EmailLabel.SHIPPER_REPLY):
            raise ReprocessRefused(
                "Only pricing and shipper replies can be reprocessed. To read this email differently, relabel it."
            )
        if not rfp_ref:
            raise ReprocessRefused("This reply is not linked to an RFP yet; relabel it with a reference first.")
        rfp = s.exec(select(Rfp).where(Rfp.rfp_ref == rfp_ref)).one()
        proposal = s.exec(select(Proposal).where(Proposal.rfp_id == rfp.id).order_by(col(Proposal.id).desc())).first()
        proposal_status = proposal.status if proposal else None
    if not runner.status(rfp_ref).get("started") or runner.status(rfp_ref).get("finished"):
        raise ReprocessRefused(f"The workflow for {rfp_ref} has finished, so there is nothing to feed this reply to.")
    waiting = {w.get("waiting") for w in runner.waiting_for(rfp_ref)}
    state = runner.values(rfp_ref)
    if label == EmailLabel.SHIPPER_REPLY:
        if proposal_status != ProposalStatus.SENT:
            raise ReprocessRefused(
                f"The proposal is {proposal_status or 'not sent yet'}; "
                "only a reply to an open proposal can be read again."
            )
    elif label not in waiting:
        raise ReprocessRefused(
            "The workflow is no longer waiting for prices. Change prices in the pricing review instead."
        )
    held = email_id in (state.get("pending_shipper_email_id"), state.get("pending_pricing_email_id"))
    if held and label not in waiting:
        raise ReprocessRefused(
            "The workflow is still handling this email at a checkpoint. Finish that checkpoint first "
            "(e.g. Skip the clarification), then reprocess."
        )
    if not processed:
        raise ReprocessRefused("This email is already waiting to be read; nothing to do.")
    return rfp_ref, label, label in waiting
