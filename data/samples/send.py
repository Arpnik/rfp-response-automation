"""Send the sample emails into a running app, without a mailbox (uses the dev-only inject endpoint, so
DEV_EMAIL_INJECTION must be true). Each email is processed exactly like one read from the app inbox.

    uv run python data/samples/send.py rfp VARIANT [--from ADDRESS]
        column, txt, docx, pdf, table-docx, table-pdf, letter, letter-file, vague, multi-leg
    uv run python data/samples/send.py pricing RFP-XXXX VARIANT
        full, missing, no-ref, invalid, sheet, table-docx, table-pdf, letter, garbled
    uv run python data/samples/send.py shipper RFP-XXXX VARIANT
        accept, reject, question, conditional, unclear

Every email body is also saved under data/samples/out/ so you can read it, or send it from a real mailbox
instead (attach the files it names).
"""

import argparse
import base64
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "out"
API = os.environ.get("BACKEND_URL", "http://localhost:8000").rstrip("/")
SHIPPER = "maya.chen@acme-freight.example"  # a new sender: the app asks you to approve it
PRICE = {"MEX-CDG": 2800, "DFW-MEX": 1240, "NRT-GRU": 3150, "DXB-MIA": 1890}  # any other lane: 1500


LANES = [  # the sample RFP's lanes: origin, destination, tons, max days, special requirements
    ("MEX", "CDG", 12.3, 11, "Dangerous-goods handling on every leg"),
    ("DFW", "MEX", 36.2, 17, "High-value security, including connecting flights"),
    ("NRT", "GRU", 76.7, 9, "Approved dangerous-goods handling"),
    ("FRA", "MEX", 50.9, 13, "Dangerous goods on every leg; oversized pieces"),
    ("FAI", "SIN", 46.1, 20, "Standard general cargo, no special services"),
    ("HKG", "LAX", 61.8, 11, "Continuous 2-8 C cold chain"),
    ("DXB", "MIA", 38.8, 9, "Keep cool if possible, handle with care"),
]
LANE_HEAD = ["Origin", "Destination", "Tons", "Max transit (days)", "Special requirements"]


def make_docx(path: Path, lines: list[str], table: list[list]) -> Path:
    """A Word file: some paragraphs, then one table (first row = headers)."""
    from docx import Document

    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    t = doc.add_table(rows=len(table), cols=len(table[0]))
    t.style = "Table Grid"
    for r, row in enumerate(table):
        for c, v in enumerate(row):
            t.cell(r, c).text = str(v)
    doc.save(path)
    return path


def make_pdf(path: Path, lines: list[str], table: list[list], after: list[str] = ()) -> Path:
    """A one-page text PDF: some lines, a ruled table (the lines let a table reader find the cells), then
    optional free-text lines below it."""

    def esc(s: object) -> str:
        return str(s).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    ops, y = [], 750
    for line in lines:
        ops.append(f"BT /F1 11 Tf 50 {y} Td ({esc(line)}) Tj ET")
        y -= 16
    cols = len(table[0])
    widths = [512 / cols] * cols if cols != 5 else [60, 75, 50, 95, 232]
    xs = [50.0]
    for w in widths:
        xs.append(xs[-1] + w)
    top, h = y - 10, 20
    for r, row in enumerate(table):
        for c, v in enumerate(row):
            ops.append(f"BT /F1 9 Tf {xs[c] + 3:.1f} {top - (r + 1) * h + 6} Td ({esc(v)}) Tj ET")
    bottom = top - len(table) * h
    ops += [f"{xs[0]} {top - r * h} m {xs[-1]} {top - r * h} l S" for r in range(len(table) + 1)]
    ops += [f"{x:.1f} {top} m {x:.1f} {bottom} l S" for x in xs]
    y = bottom - 30
    for line in after:
        ops.append(f"BT /F1 11 Tf 50 {y} Td ({esc(line)}) Tj ET")
        y -= 16
    stream = "\n".join(ops).encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    path.write_bytes(out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x))
    return path


def build_rfp_tables() -> None:
    """data/samples/rfp_table.docx and .pdf: the whole RFP (lanes and requirements) as a table in a document."""
    intro = ["Air freight RFP - Acme Freight", "Please quote the lanes below, price per ton. - Maya Chen"]
    table = [LANE_HEAD] + [list(ln) for ln in LANES]
    make_docx(HERE / "rfp_table.docx", intro, table)
    make_pdf(HERE / "rfp_table.pdf", intro, table)


# The multi-leg RFP: lanes picked so the selected route has 1, 2, 3, 4, and 5 legs (mock transit table).
# Two are written in the email body, four in the PDF's table, and two in the PDF's text below the table.
MULTI_LEG_TABLE = [
    ("AMS", "DXB", 14.2, 15, "Dangerous goods handling"),
    ("ATL", "BOG", 31.0, 14, "Fragile handling (ceramic parts)"),
    ("AMS", "NRT", 9.8, 16, "Temperature controlled 2-8 C"),
    ("ATL", "HKG", 40.0, 15, "Standard general cargo"),
]


def build_multi_leg_pdf() -> Path:
    """data/samples/rfp_multi_leg.pdf: a lane table plus two more lanes as free text under it."""
    intro = [
        "Acme Freight - Air freight RFP, Q1 2027",
        "Lanes 3 to 6. Please quote a price per ton for each lane.",
    ]
    after = [
        "Two more lanes, not in the table above:",
        "",
        "Lane 7 - Amsterdam (AMS) to Dallas (DFW): 12 tons of vaccines. They need a continuous",
        "2-8 C cold chain (temperature controlled) on every leg. Delivery within 18 days.",
        "",
        "Lane 8 - Atlanta (ATL) to Dubai (DXB): 6.5 tons of glass panels. The contents are fragile,",
        "so fragile handling is required on every leg. We can accept up to 35 days in transit.",
        "",
        "Contact: Maya Chen, Acme Freight",
    ]
    return make_pdf(HERE / "rfp_multi_leg.pdf", intro, [LANE_HEAD] + [list(r) for r in MULTI_LEG_TABLE], after)


def call(path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        API + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{path} -> {e.code}: {e.read().decode()[:300]}") from e
    except urllib.error.URLError as e:
        raise SystemExit(f"Can't reach the backend at {API} ({e.reason}). Is it running?") from e


def inject(sender: str, name: str, subject: str, body: str, files: list[Path] = (), save_as: str = "") -> None:
    if save_as:
        OUT.mkdir(exist_ok=True)
        (OUT / save_as).write_text(f"From: {sender}\nSubject: {subject}\n\n{body}")
    atts = [{"file_name": f.name, "content_b64": base64.b64encode(f.read_bytes()).decode()} for f in files]
    call(
        "/dev/inject-email",
        {"from_address": sender, "from_name": name, "subject": subject, "body_text": body, "attachments": atts},
    )
    print(f"Sent '{subject}' from {sender}" + (f" with {', '.join(f.name for f in files)}" if files else ""))


def send_rfp(variant: str, sender: str) -> None:
    if variant.startswith("table-"):  # lanes and requirements as a table inside a Word or PDF file
        build_rfp_tables()
        body = "Hi team,\n\nPlease quote the lanes in the attached RFP document.\n\nMaya Chen"
        files = [HERE / f"rfp_table.{variant.removeprefix('table-')}"]
        return inject(sender, "Maya Chen", "RFP: air freight lanes", body, files, f"rfp_{variant}.eml.txt")
    if variant in ("letter", "letter-file", "vague"):  # no table anywhere: Claude reads the lanes from the text
        letter = (HERE / "rfp_letter.txt").read_text()
        subject, _, text = letter.partition("\n\n")
        subject = subject.removeprefix("Subject: ")
        if variant == "letter":  # the whole RFP written in the email body
            return inject(sender, "Maya Chen", subject, text, [], "rfp_letter.eml.txt")
        if variant == "letter-file":  # the same letter as an attached .txt, with a short body
            body = "Hi team,\n\nOur RFP is in the attached letter.\n\nMaya Chen"
            return inject(sender, "Maya Chen", subject, body, [HERE / "rfp_letter.txt"], "rfp_letter_file.eml.txt")
        body = "Hi,\n\nWe have a few shipments out of Asia next month. Can you send us some rates?\n\nMaya"
        return inject(sender, "Maya Chen", "RFP: rates please", body, [], "rfp_vague.eml.txt")
    if variant == "multi-leg":  # lanes in the body, in a PDF table, and in the PDF's free text
        letter = (HERE / "rfp_multi_leg_email.txt").read_text()
        subject, _, body = letter.partition("\n\n")
        files = [build_multi_leg_pdf()]
        return inject(sender, "Maya Chen", subject.removeprefix("Subject: "), body, files, "rfp_multi_leg.eml.txt")
    if variant == "column":
        body = "Hi team,\n\nPlease quote the attached lanes; requirements are in the last column.\n\nMaya Chen"
        files = [HERE / "rfp_with_requirements.xlsx"]
    else:
        body = "Hi team,\n\nPlease quote the attached lanes. Our requirements are in the attached request.\n\nMaya Chen"
        files = [HERE / "rfp_lanes_only.xlsx", HERE / f"shipper_request.{variant}"]
    inject(sender, "Maya Chen", "RFP: air freight lanes", body, files, f"rfp_{variant}.eml.txt")


def open_lanes(rfp_ref: str) -> list[dict]:
    d = call(f"/rfps/{rfp_ref}")
    lanes = [ln for ln in d["lanes"] if ln["status"] in ("routed", "priced") and ln["price_state"] != "priced"]
    if not lanes:
        raise SystemExit(f"{rfp_ref} has no lane waiting for a price (approve the route plan first).")
    return lanes


def send_pricing(rfp_ref: str, variant: str) -> None:
    cfg = call("/config")
    pricing = cfg.get("pricing_email")
    if not pricing:
        raise SystemExit("Set PRICING_EMAIL in .env first: pricing replies are only trusted from that address.")
    lanes = open_lanes(rfp_ref)

    def price(ln: dict) -> int:
        return PRICE.get(f"{ln['origin']}-{ln['destination']}", 1500)

    def line(ln: dict, p: str) -> str:
        return f"{ln['lane_ref']}  {ln['origin']} -> {ln['destination']}: {p}"

    subject, files = f"Re: [{rfp_ref}] Pricing request", []
    if variant == "full":
        rows = [line(ln, f"{price(ln):,} USD per ton") for ln in lanes]
    elif variant == "missing":  # the last lane is left out: follow-up or manual price
        rows = [line(ln, f"{price(ln):,} USD per ton") for ln in lanes[:-1]] + ["(still checking the last lane)"]
    elif variant == "no-ref":  # no references at all: matched to lanes by airports
        subject = "Rates you asked for"
        rows = [f"{ln['origin']} to {ln['destination']}: {price(ln):,} USD per ton" for ln in lanes]
    elif variant == "invalid":  # 0 and per-kg prices: marked unclear, sent to pricing review
        rows = [line(lanes[0], "0 USD per ton")] + [line(ln, f"{price(ln) / 1000:.2f} USD per kg") for ln in lanes[1:]]
    elif variant.startswith("table-"):  # prices as a table inside a Word or PDF file
        OUT.mkdir(exist_ok=True)
        table = [["Lane reference", "Route", "Price per ton", "Currency"]] + [
            [ln["lane_ref"], f"{ln['origin']}-{ln['destination']}", price(ln), "USD"] for ln in lanes
        ]
        ext = variant.removeprefix("table-")
        build = make_docx if ext == "docx" else make_pdf
        doc = build(OUT / f"{rfp_ref}_prices.{ext}", [f"Rates for {rfp_ref}", "All-in, per ton."], table)
        rows, files = ["Rates are in the attached document."], [doc]
    elif variant == "letter":  # prices written in an attached letter (no table, no lane codes)
        OUT.mkdir(exist_ok=True)
        doc = OUT / f"{rfp_ref}_rates_letter.txt"
        doc.write_text(
            f"Rates for {rfp_ref}\n\n"
            + " ".join(
                f"For {ln['origin']} to {ln['destination']} we can offer {price(ln):,} US dollars per ton, all in."
                for ln in lanes
            )
            + "\n\nPricing Desk\n"
        )
        rows, files = ["Our rates are in the attached letter."], [doc]
    elif variant == "garbled":  # unreadable: Claude says it can't parse it, a person enters the prices
        rows = ["R@t3s: L0l ~ 2#00 / t ;; L0? -- 1,2?0 ... (scan error) ##/t ¿?"]
    else:  # sheet: prices in an attached CSV
        OUT.mkdir(exist_ok=True)
        sheet = OUT / f"{rfp_ref}_prices.csv"
        sheet.write_text(
            "lane_reference,price_per_ton,currency\n" + "".join(f"{ln['lane_ref']},{price(ln)},USD\n" for ln in lanes)
        )
        rows, files = ["Rates are in the attached sheet."], [sheet]
    body = f"Hi team,\n\nRates for {rfp_ref}:\n\n" + "\n".join(rows) + "\n\nRegards,\nPricing Desk"
    inject(pricing, "Pricing Desk", subject, body, files, f"{rfp_ref}_pricing_{variant}.eml.txt")


def send_shipper(rfp_ref: str, variant: str) -> None:
    d = call(f"/rfps/{rfp_ref}")
    prop = (d.get("proposal") or {}).get("proposal_ref")
    if not prop:
        raise SystemExit(f"{rfp_ref} has no proposal yet (approve the quote at Checkpoint 2 first).")
    file = {
        "accept": "accept_loose_reference",
        "reject": "reject_with_reason",
        "question": "question",
        "conditional": "conditional",
        "unclear": "no_reference_unclear",
    }[variant]
    text = (HERE / "shipper_replies" / f"{file}.txt").read_text()
    text = text.replace("{PROPOSAL_SPACED}", prop.replace("-", " - ")).replace("{PROPOSAL_REF}", prop)
    subject, _, body = text.partition("\n\n")
    inject(
        d["rfp"]["sender_address"],
        "Maya Chen",
        subject.removeprefix("Subject: "),
        body,
        [],
        f"{rfp_ref}_shipper_{variant}.eml.txt",
    )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="kind", required=True)
    r = sub.add_parser("rfp")
    r.add_argument(
        "variant",
        choices=[
            "column",
            "txt",
            "docx",
            "pdf",
            "table-docx",
            "table-pdf",
            "letter",
            "letter-file",
            "vague",
            "multi-leg",
        ],
    )
    r.add_argument("--from", dest="sender", default=SHIPPER)
    for kind, choices in (
        ("pricing", ["full", "missing", "no-ref", "invalid", "sheet", "table-docx", "table-pdf", "letter", "garbled"]),
        ("shipper", ["accept", "reject", "question", "conditional", "unclear"]),
    ):
        s = sub.add_parser(kind)
        s.add_argument("rfp_ref")
        s.add_argument("variant", choices=choices)
    a = p.parse_args()
    if a.kind == "rfp":
        send_rfp(a.variant, a.sender)
    elif a.kind == "pricing":
        send_pricing(a.rfp_ref.upper(), a.variant)
    else:
        send_shipper(a.rfp_ref.upper(), a.variant)


if __name__ == "__main__":
    main()
