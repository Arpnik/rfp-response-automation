"""parse_pricing_replies: a spreadsheet reply is read deterministically; a text reply goes to the LLM.

The latest price for a lane wins (user decision): older rows stay for the audit trail but stop being current.
Unclear prices are stored as unclear and sent to a human; they are never guessed (§15).
"""

from pathlib import Path

from sqlmodel import select

from ai_workflows.llm.client import structured_call
from ai_workflows.nodes._common import mark_processed, wait_for_human
from ai_workflows.nodes._pricing import price_problem, priceable_lanes, pricing_lane_table, pricing_status
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import need, one, pricing_request_for
from ai_workflows.tools.imports.documents import MAX_CHARS, request_text
from ai_workflows.tools.imports.reader import list_sheets, read_sheet
from ai_workflows.tools.imports.service import create_import, get_job
from ai_workflows.tools.triage.rules import has_price_table
from models.db.tables import EmailAttachment, EmailMessage, ImportJob, Lane, PricingResponse
from models.domain.enums import CheckpointType, ImportDataset, ImportSource, ImportStatus, LaneStatus
from models.llm.outputs import PricingReplyExtraction
from models.workflow.state import RfpWorkflowState


def save_price(
    lane_id: int,
    *,
    price: float | None,
    currency: str | None,
    unclear: bool,
    reason: str | None,
    raw_text: str,
    method: str,
    confidence: float | None,
    email_id: int | None,
) -> None:
    # Never store 0 or a negative price as usable: keep it, flagged unclear, so a person sees the error.
    problem = price_problem(price) if price is not None else None
    if problem:
        unclear, reason = True, f"Invalid price: {problem}" + (f" {reason}" if reason else "")
    with session_scope() as s:
        req = need(pricing_request_for(s, lane_id), f"pricing request for lane {lane_id}")
        for old in s.exec(
            select(PricingResponse).where(
                PricingResponse.pricing_request_id == req.id, PricingResponse.is_current == True
            )
        ).all():
            old.is_current = False
        s.add(
            PricingResponse(
                pricing_request_id=req.id,
                email_message_id=email_id,
                price_per_ton=price,
                currency=(currency or "USD").upper(),
                unclear=unclear,
                unclear_reason=reason,
                raw_text=raw_text,
                method=method,
                confidence=confidence,
                is_current=True,
            )
        )
        req.status = "unclear" if unclear else "answered"
        lane = one(s, Lane, lane_id)
        lane.status = LaneStatus.ROUTED if unclear else LaneStatus.PRICED


def parse_pricing_replies(state: RfpWorkflowState) -> dict:
    email_id = need(state.pending_pricing_email_id, "pricing reply email")
    with session_scope() as s:
        email = one(s, EmailMessage, email_id)
        lanes = {ln.lane_ref.upper(): ln.id for ln in priceable_lanes(s, state.rfp_id)}
        lane_table = pricing_lane_table(s, state.rfp_id)  # the complete table, so prices match the right lane
        atts = s.exec(select(EmailAttachment).where(EmailAttachment.email_message_id == email_id)).all()
        sheet = next((a for a in atts if has_price_table(a.file_name, Path(a.stored_path).read_bytes())), None)
        # Prices written in an attached letter (.txt, .docx, .pdf, no table) are read along with the body.
        docs = [(a.file_name, Path(a.stored_path).read_bytes()) for a in atts if a is not sheet]
        snap = (email.message_id, email.subject, request_text(email.body_text, docs))
        _, still_missing, _ = pricing_status(s, state.rfp_id)
        unpriced = [ln.lane_ref for ln in still_missing]
    message_id, subject, body = snap

    entries: list[dict] = []
    if sheet is not None:
        entries = _from_spreadsheet(state, sheet, email_id)
        method = "table"
    if not entries:
        method = "llm"
        if sheet is not None:  # the spreadsheet gave no prices as a table: Claude reads it as text too
            body += sheet_text(sheet.file_name, Path(sheet.stored_path).read_bytes())
        res = structured_call(
            "pricing_reply",
            PricingReplyExtraction,
            {"message_id": message_id, "subject": subject, "body": body, "lane_table": lane_table},
            node="parse_pricing_replies",
            action="llm_extract",
            source_ref=f"email:{message_id}",
            thread_ref=state.rfp_ref,
            email_message_id=email_id,
        )
        if res.output:
            entries = [
                {
                    "ref": p.lane_reference,
                    "price": p.price_per_ton,
                    "currency": p.currency,
                    "unclear": p.unclear or not res.accepted,
                    "reason": p.unclear_reason
                    or (
                        None
                        if res.accepted
                        else f"Extraction confidence {res.output.confidence:.2f} is below the threshold."
                    ),
                    "confidence": res.output.confidence,
                }
                for p in res.output.lanes
            ]
            if res.output.cannot_parse:  # a person reads the email and enters the prices (pricing review)
                why = (res.output.cannot_parse_reason or "the prices could not be read").rstrip(". ")
                got = {(e["ref"] or "").upper() for e in entries}
                entries += [
                    {
                        "ref": ref,
                        "price": None,
                        "currency": None,
                        "unclear": True,
                        "reason": f"Claude couldn't read the prices in this reply: {why}. "
                        "Read the email and enter them.",
                        "confidence": res.output.confidence,
                    }
                    for ref in unpriced
                    if ref.upper() not in got
                ]
    applied, ignored = [], []
    for e in entries:
        ref = (e["ref"] or "").upper()
        if ref not in lanes:
            ignored.append(e["ref"] or "(no reference)")
            continue
        save_price(
            lanes[ref],
            price=e["price"],
            currency=e["currency"],
            unclear=e["unclear"],
            reason=e["reason"],
            raw_text=body if method == "llm" else f"row for {ref}",
            method=method,
            confidence=e.get("confidence"),
            email_id=email_id,
        )
        applied.append(f"{ref}: {'UNCLEAR' if e['unclear'] else f'{e["price"]} {e["currency"] or "USD"}/t'}")
    mark_processed(email_id)
    record_step(
        "parse_pricing_replies",
        f"apply_{method}",
        source_ref=f"email:{message_id}",
        thread_ref=state.rfp_ref,
        email_message_id=email_id,
        reasoning=f"Applied {len(applied)} price(s) from this reply (latest price per lane wins)."
        + (f" Ignored references not in this RFP: {', '.join(ignored)}." if ignored else "")
        + ("" if entries else " No prices could be read from this reply."),
        output={"applied": applied, "ignored": ignored},
    )
    return {"pending_pricing_email_id": None}


def sheet_text(file_name: str, content: bytes) -> str:
    """A spreadsheet attachment as text for the LLM: each sheet's rows, cells separated by ' | '."""
    try:
        parts = []
        names: list[str | None] = list(list_sheets(content, file_name)) or [None]
        for name in names:
            data = read_sheet(content, file_name, name)
            rows = [data.headers, *data.rows]
            lines = [" | ".join("" if c is None else str(c) for c in r) for r in rows]
            parts.append((f"[{name}]\n" if name else "") + "\n".join(lines))
        text = "\n\n".join(parts)[:MAX_CHARS]
    except Exception:  # unreadable file: the body is still read
        return ""
    return f"\n\n--- Attached file: {file_name} ---\n{text}" if text.strip() else ""


def _from_spreadsheet(state: RfpWorkflowState, att: EmailAttachment, email_id: int) -> list[dict]:
    with session_scope() as s:  # resuming after a mapping review: reuse the job
        job = s.exec(
            select(ImportJob).where(
                ImportJob.source_ref == str(email_id), ImportJob.dataset == ImportDataset.PRICING_REPLY
            )
        ).first()
    if job is None:
        job = _new_pricing_import(state, att, email_id)
    while job.status in (ImportStatus.NEEDS_SHEET, ImportStatus.NEEDS_MAPPING_REVIEW):
        wait_for_human(
            state,
            CheckpointType.COLUMN_MAPPING_REVIEW,
            {"import_job_id": job.id, "file_name": job.file_name, "status": job.status},
            node="parse_pricing_replies",
            reasoning=f"Pricing spreadsheet '{att.file_name}' needs review.",
        )
        job = get_job(job.id)
    if job.status != ImportStatus.MAPPED:
        return []
    return [
        {
            "ref": r["lane_reference"],
            "price": r["price_per_ton"],
            "currency": r.get("currency") or "USD",
            "unclear": False,
            "reason": None,
            "confidence": 1.0,
        }
        for r in job.rows
    ]


def _new_pricing_import(state: RfpWorkflowState, att: EmailAttachment, email_id: int):
    content = Path(att.stored_path).read_bytes()
    return create_import(
        content,
        att.file_name,
        ImportDataset.PRICING_REPLY,
        ImportSource.EMAIL_ATTACHMENT,
        source_ref=str(email_id),
        thread_ref=state.rfp_ref,
        email_message_id=email_id,
    )


def check_all_lanes_priced(state: RfpWorkflowState) -> dict:
    with session_scope() as s:
        priced, missing, unclear = pricing_status(s, state.rfp_id)
    record_step(
        "check_all_lanes_priced",
        "check",
        source_ref=f"rfp:{state.rfp_ref}#pricing",
        thread_ref=state.rfp_ref,
        reasoning=f"{len(priced)} priced, {len(missing)} missing, {len(unclear)} unclear.",
        output={"missing": [ln.lane_ref for ln in missing], "unclear": [ln.lane_ref for ln in unclear]},
    )
    if unclear:
        return {"branch": "pricing_review"}
    if missing:
        return {"branch": "wait"}
    return {"branch": "complete"}
