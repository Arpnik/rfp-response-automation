"""parse_pricing_replies: Claude reads the whole pricing reply and returns the prices (user decision).

Everything in the email goes in one call: the body and the text of every attachment (PDF, Word, .txt,
CSV and Excel, each spreadsheet row as one line), with the complete lane table of the RFP. Claude is the
only source of prices; nothing is read from a spreadsheet by code. Files that can't be read as text (an
image, a scanned PDF) are named in the prompt and in the step log.

The latest price for a lane wins (user decision): older rows stay for the audit trail but stop being current.
Unclear prices are stored as unclear and sent to a human; they are never guessed (§15).
"""

from sqlmodel import select

from ai_workflows.llm.client import structured_call
from ai_workflows.nodes._common import mark_processed
from ai_workflows.nodes._pricing import price_problem, priceable_lanes, pricing_lane_table, pricing_status
from ai_workflows.nodes.triage_email import to_domain
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import need, one, pricing_request_for
from ai_workflows.tools.imports.documents import read_email
from models.config.settings import get_settings
from models.db.tables import EmailAttachment, EmailMessage, Lane, PricingResponse
from models.domain.enums import LaneStatus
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
    elif price is None:  # no figure (e.g. only per-leg prices): never a usable price
        unclear, reason = True, reason or "No price per ton given."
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
        lane_table = pricing_lane_table(s, state.rfp_id)  # every lane of the RFP, so prices match the right one
        atts = s.exec(select(EmailAttachment).where(EmailAttachment.email_message_id == email_id)).all()
        reply = to_domain(email, list(atts))  # loaded like every other email
        # Everything goes to Claude: the body and every attachment, spreadsheets included (Claude only).
        read = read_email(reply.body_text, reply.attachments)
        message_id, subject, body = reply.message_id, reply.subject, read.text
        _, still_missing, _ = pricing_status(s, state.rfp_id)
        unpriced = [ln.lane_ref for ln in still_missing]
    unreadable = read.not_read
    method = "llm"

    entries: list[dict] = []
    res = structured_call(
        "pricing_reply",
        PricingReplyExtraction,
        {"message_id": message_id, "subject": subject, "body": body, "lane_table": lane_table},
        node="parse_pricing_replies",
        action="llm_extract",
        source_ref=f"email:{message_id}",
        threshold=get_settings().triage_min_confidence,  # below it, every price read goes to a person
        thread_ref=state.rfp_ref,
        email_message_id=email_id,
    )
    if res.output is None:  # the call failed or the answer never validated: a person reads the email
        entries = [
            {
                "ref": ref,
                "price": None,
                "currency": None,
                "unclear": True,
                "reason": f"Claude couldn't read this reply ({(res.error or 'no answer')[:200]}). Read the email and "
                "enter the prices.",
                "confidence": None,
            }
            for ref in unpriced
        ]
    else:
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
                    "reason": f"Claude couldn't read the prices in this reply: {why}. Read the email and enter them.",
                    "confidence": res.output.confidence,
                }
                for ref in unpriced
                if ref.upper() not in got
            ]
    applied, ignored = [], []
    for e in entries:
        ref = (e["ref"] or "").upper()
        if ref not in lanes:
            ignored.append(e["ref"] or "(no lane reference)")
            continue
        save_price(
            lanes[ref],
            price=e["price"],
            currency=e["currency"],
            unclear=e["unclear"],
            reason=e["reason"],
            raw_text=body,
            method=method,
            confidence=e.get("confidence"),
            email_id=email_id,
        )
        applied.append(f"{ref}: {'UNCLEAR' if e['unclear'] else f'{e["price"]} {e["currency"] or "USD"}/t'}")
    mark_processed(email_id)
    record_step(
        "parse_pricing_replies",
        "apply_llm",
        source_ref=f"email:{message_id}",
        thread_ref=state.rfp_ref,
        email_message_id=email_id,
        reasoning=f"Applied {len(applied)} price(s) from this reply (latest price per lane wins)."
        + (f" Ignored (not a lane being priced): {', '.join(ignored)}." if ignored else "")
        + ("" if entries else " No prices could be read from this reply.")
        + (f" Attachments that couldn't be read as text: {', '.join(unreadable)}." if unreadable else ""),
        output={
            "applied": applied,
            "ignored": ignored,
            "attachments_read": read.read,
            "attachments_unreadable": unreadable,
        },
    )
    return {"pending_pricing_email_id": None}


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
