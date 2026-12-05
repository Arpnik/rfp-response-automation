from pathlib import Path

from ai_workflows.tools.references.matching import KnownReference
from ai_workflows.tools.triage.pipeline import TriageContext, triage
from models.domain.email import AttachmentData, InboundEmail
from models.domain.enums import EmailLabel, ReferenceKind, ReviewReason, TriageMethod
from models.llm.outputs import EmailTriage

DATA = Path(__file__).resolve().parents[2] / "data" / "Air_Freight_RFP_Mock_Data.xlsx"
PRICING, SHIPPER, PROMO = "pricing@x.com", "maya@shipper.com", "deals@promo.com"
CTX = TriageContext(
    known_refs={
        "RFP-7Q2K-L03": KnownReference("RFP-7Q2K-L03", ReferenceKind.LANE, PRICING),
        "PRP-ABCD": KnownReference("PRP-ABCD", ReferenceKind.PROPOSAL, SHIPPER),
    },
    sent_ids={"<q1@app>": KnownReference("PRP-ABCD", ReferenceKind.PROPOSAL, SHIPPER)},
    blocked_senders={"spam@bad.com"},
    threshold=0.85,
)


def email(sender, subject="", body="", **kw):
    return InboundEmail(message_id="<m1>", from_address=sender, subject=subject, body_text=body, **kw)


def no_llm(e):
    raise AssertionError("LLM must not be called when a deterministic rule decides")


def llm_says(label, conf):
    return lambda e: (EmailTriage(label=label, confidence=conf, reasoning="r", evidence=[]), conf >= 0.85, None)


def test_reference_match_is_deterministic():
    o = triage(email(PRICING, "Re: [RFP-7Q2K-L03] Pricing request", "1200 USD/t"), CTX, no_llm)
    assert o.label == EmailLabel.PRICING_REPLY and o.method == TriageMethod.DETERMINISTIC


def test_marketing_quoting_real_proposal_reference_goes_to_review():
    o = triage(email(PROMO, "Can we beat PRP-ABCD's price?", "Our rates are lower"), CTX, no_llm)
    assert o.label == EmailLabel.NEEDS_REVIEW and o.review_reason == ReviewReason.REFERENCE_SENDER_MISMATCH


def test_thread_match():
    o = triage(email(SHIPPER, "Re: your quote", "We accept", in_reply_to="<q1@app>"), CTX, no_llm)
    assert o.label == EmailLabel.SHIPPER_REPLY and o.rule == "thread_match"


def test_lane_table_attachment_is_rfp():
    att = AttachmentData(file_name="lanes.xlsx", content=DATA.read_bytes())
    o = triage(email("new@unknown.com", "hello", "see attached", attachments=[att]), CTX, no_llm)
    assert o.label == EmailLabel.RFP and o.lane_attachment == "lanes.xlsx"


def test_unusual_headers_csv_still_detected():
    csv = b"Gateway A,Gateway B,Payload,Promise\nJFK,CDG,4,5\nLAX,NRT,3,7\n"
    att = AttachmentData(file_name="needs.csv", content=csv)
    assert triage(email("x@y.com", "lanes", "", attachments=[att]), CTX, no_llm).label == EmailLabel.RFP


def test_rfp_subject():
    o = triage(email("x@y.com", "RFP: Q3 air freight", "JFK to CDG, 5 tons, 4 days max"), CTX, no_llm)
    assert o.label == EmailLabel.RFP and o.rule == "rfp_subject"


def test_blocked_sender_is_other():
    o = triage(email("spam@bad.com", "RFP!!!", "JFK to CDG 5 tons"), CTX, no_llm)
    assert o.label == EmailLabel.OTHER and o.rule == "blocked_sender"


def test_marketing_goes_to_llm_other():
    o = triage(email(PROMO, "50% off webinars", "Join our webinar"), CTX, llm_says("other", 0.97))
    assert o.label == EmailLabel.OTHER and o.method == TriageMethod.LLM and o.confidence == 0.97


def test_threshold_just_below_and_at():
    below = triage(email(PROMO, "hi", "?"), CTX, llm_says("other", 0.84))
    assert below.label == EmailLabel.NEEDS_REVIEW and below.review_reason == ReviewReason.LOW_CONFIDENCE
    assert below.threshold == 0.85 and below.llm_label == "other"
    at = triage(email(PROMO, "hi", "?"), CTX, llm_says("other", 0.85))
    assert at.label == EmailLabel.OTHER


def test_pricing_reply_without_reference_never_auto_linked():
    o = triage(email(PRICING, "prices", "1200 per ton"), CTX, llm_says("pricing_reply", 0.99))
    assert o.label == EmailLabel.NEEDS_REVIEW and o.review_reason == ReviewReason.NO_REFERENCE


def test_shipper_with_one_open_proposal_linked_without_reference():
    ctx = TriageContext(**{**CTX.__dict__, "open_proposals_by_sender": {SHIPPER: ["PRP-ABCD"]}})
    o = triage(email(SHIPPER, "decision", "we accept"), ctx, no_llm)
    assert o.label == EmailLabel.SHIPPER_REPLY and o.rule == "shipper_open_proposal"
    assert o.matched_refs == ["PRP-ABCD"]


def test_llm_failure_goes_to_review():
    o = triage(email(PROMO, "hi", "?"), CTX, lambda e: (None, False, "boom"))
    assert o.label == EmailLabel.NEEDS_REVIEW and o.review_reason == ReviewReason.LLM_FAILED
