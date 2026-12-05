from ai_workflows.tools.references.codes import REF_RE, find_references, lane_ref, new_rfp_ref, rfp_root
from ai_workflows.tools.references.matching import KnownReference, match_by_reference, match_by_thread
from models.domain.enums import EmailLabel, ReferenceKind, ReviewReason

PRICING = "pricing@example.com"
SHIPPER = "maya@shipper.com"
MARKETING = "promo@marketing.com"
KNOWN = {
    "RFP-7Q2K": KnownReference("RFP-7Q2K", ReferenceKind.RFP, SHIPPER),
    "RFP-7Q2K-L03": KnownReference("RFP-7Q2K-L03", ReferenceKind.LANE, PRICING),
    "RFP-7Q2K-L04": KnownReference("RFP-7Q2K-L04", ReferenceKind.LANE, PRICING),
    "PRP-ABCD": KnownReference("PRP-ABCD", ReferenceKind.PROPOSAL, SHIPPER),
}


def m(sender, subject="", body="", header=None):
    return match_by_reference(message_id="<m1>", sender=sender, subject=subject, body=body, ref_header=header,
                              known=KNOWN)


def test_codes_format():
    ref = new_rfp_ref(lambda r: False)
    assert REF_RE.fullmatch(ref) and lane_ref(ref, 3) == f"{ref}-L03"
    assert rfp_root("RFP-7Q2K-L03") == "RFP-7Q2K"
    assert find_references("Re: [rfp-7q2k-l03] price", "Reference: RFP-7Q2K-L03") == ["RFP-7Q2K-L03"]


def test_correct_reference_from_expected_sender():
    r = m(PRICING, subject="Re: [RFP-7Q2K-L03] Pricing request")
    assert r.label == EmailLabel.PRICING_REPLY and r.matched_refs == ["RFP-7Q2K-L03"]
    assert r.evidence[0]["cell"] == "subject"


def test_shipper_reply_with_proposal_ref():
    assert m(SHIPPER, subject="Re: [PRP-ABCD] Your quote").label == EmailLabel.SHIPPER_REPLY


def test_same_reference_from_marketing_sender_never_matches():
    r = m(MARKETING, subject="Question about PRP-ABCD pricing")
    assert r.label == EmailLabel.NEEDS_REVIEW and r.review_reason == ReviewReason.REFERENCE_SENDER_MISMATCH


def test_two_references_for_different_rfps():
    r = m(PRICING, body="RFP-7Q2K-L03 and RFP-9ZZZ-L01")
    assert r.review_reason == ReviewReason.MULTIPLE_REFERENCES


def test_two_lanes_of_same_rfp_is_fine():
    r = m(PRICING, body="RFP-7Q2K-L03: 1200\nRFP-7Q2K-L04: 1500")
    assert r.label == EmailLabel.PRICING_REPLY and set(r.matched_refs) == {"RFP-7Q2K-L03", "RFP-7Q2K-L04"}


def test_unknown_reference():
    assert m(PRICING, subject="[RFP-ZZZZ-L01]").review_reason == ReviewReason.UNKNOWN_REFERENCE


def test_header_only_reference():
    assert m(PRICING, header="RFP-7Q2K-L03").label == EmailLabel.PRICING_REPLY


def test_no_reference_falls_through():
    assert m(PRICING, subject="hello").label is None


def test_thread_match_and_mismatch():
    sent = {"<out1@x>": KNOWN["RFP-7Q2K-L03"]}
    ok = match_by_thread(sender=PRICING, in_reply_to="<out1@x>", references=None, sent_ids=sent)
    assert ok.label == EmailLabel.PRICING_REPLY and ok.rule == "thread_match"
    bad = match_by_thread(sender=MARKETING, in_reply_to=None, references="<zz> <out1@x>", sent_ids=sent)
    assert bad.review_reason == ReviewReason.REFERENCE_SENDER_MISMATCH
    none = match_by_thread(sender=PRICING, in_reply_to="<other>", references=None, sent_ids=sent)
    assert none.label is None


def test_rfp_reference_from_pricing_after_request():
    known = {**KNOWN, "RFP-7Q2K": KnownReference("RFP-7Q2K", ReferenceKind.RFP, SHIPPER, pricing_sender=PRICING)}
    r = match_by_reference(message_id="<m>", sender=PRICING, subject="Re: [RFP-7Q2K] Pricing request", body="",
                           ref_header=None, known=known)
    assert r.label == EmailLabel.PRICING_REPLY and r.rule == "rfp_reference_from_pricing"
    r2 = match_by_reference(message_id="<m>", sender=MARKETING, subject="[RFP-7Q2K]", body="", ref_header=None,
                            known=known)
    assert r2.label == EmailLabel.NEEDS_REVIEW
