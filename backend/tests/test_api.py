import io
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parents[2] / "data" / "Air_Freight_RFP_Mock_Data.xlsx"


def upload(client, content, name, dataset, sheet=None):
    data = {"dataset": dataset}
    if sheet:
        data["sheet"] = sheet
    return client.post("/imports", files={"file": (name, content)}, data=data)


def test_health_and_config(client):
    assert client.get("/health").json()["ok"]
    cfg = client.get("/config").json()
    assert cfg["threshold"] == 0.85 and cfg["flights_loaded"] == 0


def test_workbook_asks_for_sheet_then_loads_transit_table(client):
    r = upload(client, DATA.read_bytes(), DATA.name, "transit_table").json()
    assert r["status"] == "needs_sheet" and r["available_sheets"] == ["Shipper RFP", "Transit Table"]
    r = client.post(f"/imports/{r['id']}/mapping/decision", json={"reviewer": "alex", "sheet": "Transit Table"}).json()
    assert r["status"] == "mapped" and r["flights_loaded"] == 100
    assert client.get("/config").json()["flights_loaded"] == 100


def test_settings_roundtrip_and_lowest_cost_disabled(client):
    s = client.get("/settings/route-priority").json()
    assert s["priority"] == "fewest_legs_then_transit" and s["max_legs"] == 2
    assert not next(o for o in s["options"] if o["value"] == "lowest_cost")["enabled"]
    r = client.put(
        "/settings/route-priority", json={"priority": "transit_then_fewest_legs", "max_legs": 3, "changed_by": "alex"}
    ).json()
    assert r["priority"] == "transit_then_fewest_legs" and r["max_legs"] == 3 and r["changed_by"] == "alex"
    assert r["auto_approve_route_plan"] is False  # auto mode is off until someone turns it on
    body = {"priority": "transit_then_fewest_legs", "max_legs": 3, "changed_by": "alex"}
    r = client.put("/settings/route-priority", json={**body, "auto_approve_route_plan": True}).json()
    assert r["auto_approve_route_plan"] is True
    assert client.put("/settings/route-priority", json=body).json()["auto_approve_route_plan"] is True  # omitted: kept
    assert (
        client.put(
            "/settings/route-priority", json={"priority": "lowest_cost", "max_legs": 2, "changed_by": "alex"}
        ).status_code
        == 422
    )


def test_uploaded_rfp_runs_to_checkpoint_one(client):
    upload(client, DATA.read_bytes(), DATA.name, "transit_table", "Transit Table")
    df = pd.read_excel(DATA, sheet_name="Shipper RFP").iloc[1:4]
    buf = io.BytesIO()
    df.to_csv(buf, index=False)
    job = upload(client, buf.getvalue(), "rfp.csv", "rfp_lanes").json()
    assert job["status"] == "mapped" and job["valid_row_count"] == 3
    rfp = client.post("/rfps", json={"import_job_id": job["id"], "sender_address": "new@shipper.test"}).json()
    ref = rfp["rfp_ref"]

    detail = client.get(f"/rfps/{ref}").json()
    assert detail["rfp"]["status"] == "pending_review" and len(detail["lanes"]) == 3
    r = client.post(f"/rfps/{ref}/shipper/decision", json={"action": "approve", "reviewer": "alex", "name": "New Co"})
    assert r.status_code == 200

    detail = client.get(f"/rfps/{ref}").json()
    pending = [c for c in detail["checkpoints"] if c["status"] == "pending"]
    assert [c["type"] for c in pending] in (["route_plan_approval"], ["lane_override"])
    assert detail["lanes"][0]["lane_ref"] == f"{ref}-L01"

    lane = client.get(f"/rfps/{ref}/lanes/{ref}-L01").json()
    assert lane["parsed_requirements"] == ["DANGEROUS_GOODS"] and lane["candidate_routes"]

    steps = client.get(f"/rfps/{ref}/steps").json()["items"]
    assert any(s["status"] == "waiting_for_human" for s in steps)
    assert all(s["source_ref"] and s["reasoning"] for s in steps)
    assert client.get(f"/steps?thread_ref={ref}&lane_ref={ref}-L01").json()["items"]

    # A second decision on a decided checkpoint is refused.
    decided = next(c for c in client.get(f"/rfps/{ref}").json()["checkpoints"] if c["type"] == "shipper_review")
    r = client.post(
        f"/rfps/{ref}/checkpoints/{decided['id']}/decision",
        json={"status": "approved", "reviewer": "x", "decision": {}},
    )
    assert r.status_code == 409
    shippers = client.get("/shippers").json()["items"]
    assert shippers[0]["status"] == "active" and shippers[0]["addresses"][0]["match_source"] == "approved"


TRANSIT = b"origin,destination,transit_days,services\nAAA,BBB,5,\n"


def test_transit_tables_list_invalidate_and_revalidate(client):
    first = upload(client, TRANSIT, "q1.csv", "transit_table").json()["id"]
    second = upload(client, TRANSIT.replace(b"5", b"3"), "q2.csv", "transit_table").json()["id"]
    r = client.get("/settings/transit-tables").json()
    assert [t["import_job_id"] for t in r["tables"]] == [second, first]
    assert r["valid_tables"] == 2 and r["flights_in_graph"] == 1  # same pair: newest file wins
    assert [t["flights_in_use"] for t in r["tables"]] == [1, 0]

    r = client.post(f"/settings/transit-tables/{second}", json={"valid": False, "changed_by": "alex"}).json()
    assert r["valid_tables"] == 1 and r["tables"][0]["valid"] is False
    assert r["tables"][0]["last_changed_by"] == "alex" and r["tables"][1]["flights_in_use"] == 1
    assert client.get("/config").json()["flights_loaded"] == 1

    r = client.post(f"/settings/transit-tables/{first}", json={"valid": False, "changed_by": "alex"}).json()
    assert r["flights_in_graph"] == 0
    assert client.post("/settings/transit-tables/999", json={"valid": True, "changed_by": "a"}).status_code == 404


def _inject_with_attachments(client, files):
    import base64

    body = {
        "from_address": "buyer@shipper.test",
        "subject": "RFP for air freight",
        "body_text": "Please quote the attached lanes.",
        "attachments": [
            {"file_name": n, "content_type": ct, "content_b64": base64.b64encode(c).decode()} for n, ct, c in files
        ],
    }
    return client.post("/dev/inject-email", json=body)


def test_attachment_preview_and_inline_view(client, monkeypatch):
    from models.config.settings import get_settings

    monkeypatch.setenv("DEV_EMAIL_INJECTION", "true")
    get_settings.cache_clear()
    csv = b"origin,destination,tons,max_transit_days\nFRA,JFK,10,5\n"
    html = b"<script>alert(1)</script>"
    r = _inject_with_attachments(
        client,
        [("lanes.csv", "text/csv", csv), ("page.html", "text/html", html), ("a.pdf", "application/pdf", b"%PDF")],
    )
    assert r.status_code < 300, r.text
    item = client.get(f"/inbox/{client.get('/inbox').json()['items'][0]['id']}").json()
    ids = {a["file_name"]: a["id"] for a in item["attachments"]}

    p = client.get(f"/attachments/{ids['lanes.csv']}/preview").json()
    assert p["headers"] == ["origin", "destination", "tons", "max_transit_days"] and p["total_rows"] == 1
    assert client.get(f"/attachments/{ids['a.pdf']}/preview").status_code == 415

    pdf = client.get(f"/attachments/{ids['a.pdf']}?inline=1")
    assert pdf.headers["content-disposition"].startswith("inline")
    page = client.get(f"/attachments/{ids['page.html']}?inline=1")  # never rendered by the browser
    assert page.headers["content-disposition"].startswith("attachment")
    assert page.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"/attachments/{ids['lanes.csv']}").headers["content-disposition"].startswith("attachment")

    rfps = client.get("/rfps").json()["items"]
    assert rfps, "the email should be triaged as an RFP"
    detail = client.get(f"/rfps/{rfps[0]['rfp_ref']}").json()  # original email's files are on the RFP too
    assert {a["file_name"] for a in detail["attachments"]} == set(ids)


def test_simulate_pricing_reply_prices_every_open_lane(client, monkeypatch):
    from models.config.settings import get_settings

    monkeypatch.setenv("PRICING_EMAIL_PASSWORD", "")  # never send for real from a test: inject instead
    get_settings.cache_clear()
    upload(client, DATA.read_bytes(), DATA.name, "transit_table", "Transit Table")
    df = pd.read_excel(DATA, sheet_name="Shipper RFP").iloc[1:3]  # MEX→CDG, DFW→MEX: both routable
    buf = io.BytesIO()
    df.to_csv(buf, index=False)
    job = upload(client, buf.getvalue(), "rfp.csv", "rfp_lanes").json()
    ref = client.post("/rfps", json={"import_job_id": job["id"], "sender_address": "new@shipper.test"}).json()[
        "rfp_ref"
    ]
    client.post(f"/rfps/{ref}/shipper/decision", json={"action": "approve", "reviewer": "alex", "name": "New Co"})
    cp = next(c for c in client.get(f"/rfps/{ref}").json()["checkpoints"] if c["status"] == "pending")
    assert cp["type"] == "route_plan_approval"
    decision = {"status": "approved", "reviewer": "alex", "decision": {"action": "approve"}}
    client.post(f"/rfps/{ref}/checkpoints/{cp['id']}/decision", json=decision)
    assert client.get(f"/rfps/{ref}").json()["rfp"]["waiting_on"] == "pricing"

    r = client.post(f"/dev/rfps/{ref}/simulate-pricing-reply").json()
    assert r["via"] == "inject" and r["lanes"] == 2
    detail = client.get(f"/rfps/{ref}").json()
    assert detail["pricing"]["priced"] == 2  # both read; the run moved on to the quote
    assert any(c["type"] == "quote_approval" and c["status"] == "pending" for c in detail["checkpoints"])
    reply = next(e for e in client.get(f"/rfps/{ref}/emails").json()["emails"] if e["kind"] == "pricing_reply")
    assert "incl. dangerous goods" in reply["body_text"]  # each price names the services it includes
    # Nothing left to price.
    assert client.post(f"/dev/rfps/{ref}/simulate-pricing-reply").status_code == 409


LETTER = (
    "Hi team, please quote:\n"
    "- MEX to CDG, 12.3 tons, 11 days: dangerous goods on every leg\n"
    "- DFW to MEX, 36.2 tons, 17 days\n"
)


def _lanes(job):
    return [dict(zip(job["headers"], r, strict=False)) for r in job["sample_rows"]]


def test_an_rfp_file_without_a_table_is_read_by_claude_and_confirmed(client):
    samples = Path(__file__).resolve().parents[2] / "data" / "samples"
    # The written request names the 7 routes but no tons or days: Claude reads what it can; a person completes it.
    for name in ("shipper_request.txt", "shipper_request.docx", "shipper_request.pdf"):
        r = upload(client, (samples / name).read_bytes(), name, "rfp_lanes")
        assert r.status_code == 200, r.text
        job = r.json()
        assert job["status"] == "needs_mapping_review" and job["source_text"], name
        assert job["row_count"] == 7 and job["valid_row_count"] == 0 and not job["extraction"]["cannot_parse"]
    lanes = _lanes(job)
    assert (lanes[0]["origin"], lanes[0]["destination"], lanes[0]["tons"]) == ("MEX", "CDG", None)

    url = f"/imports/{job['id']}/mapping/decision"
    r = client.post(url, json={"reviewer": "alex", "rows": lanes})
    assert r.status_code == 422 and "Lane 1, tons" in r.json()["detail"]  # incomplete lanes are refused
    for i, ln in enumerate(lanes):
        ln["tons"], ln["max_transit_days"] = 10 + i, "12"
    r = client.post(url, json={"reviewer": "alex", "rows": lanes}).json()
    assert r["status"] == "mapped" and r["valid_row_count"] == 7

    # Nothing Claude can read: flagged as cannot-parse, with an empty lane table for a person to fill.
    r = upload(client, b"Thanks for the call yesterday, talk soon.", "note.txt", "rfp_lanes").json()
    assert r["status"] == "needs_mapping_review" and r["extraction"]["cannot_parse"] and r["row_count"] == 0
    assert "No origin-destination pairs" in r["extraction"]["reason"]
    # Only RFP lanes are read from text; a transit table still needs a real table.
    assert upload(client, b"just words", "x.txt", "transit_table").status_code == 422


def test_text_lanes_skip_review_only_in_auto_mode_when_confident(client):
    r = upload(client, LETTER.encode(), "letter.txt", "rfp_lanes").json()
    assert r["status"] == "needs_mapping_review" and not r["extraction"]["auto_accepted"]  # auto mode is off
    body = {"priority": "fewest_legs_then_transit", "max_legs": 2, "changed_by": "alex"}
    client.put("/settings/route-priority", json={**body, "auto_approve_route_plan": True})
    r = upload(client, LETTER.encode() + b" ", "letter2.txt", "rfp_lanes").json()
    assert r["status"] == "mapped" and r["valid_row_count"] == 2 and r["extraction"]["auto_accepted"]
    r = upload(client, b"- FRA to JFK, 5 tons\n", "partial.txt", "rfp_lanes").json()  # no time limit: a person checks
    assert r["status"] == "needs_mapping_review"


def test_an_emailed_rfp_without_a_table_waits_for_the_lanes_then_runs(client, monkeypatch):
    from models.config.settings import get_settings

    monkeypatch.setenv("DEV_EMAIL_INJECTION", "true")
    get_settings.cache_clear()
    body = {"from_address": "buyer@shipper.test", "subject": "RFP for air freight", "body_text": LETTER}
    assert client.post("/dev/inject-email", json=body).status_code < 300
    rfp = client.get("/rfps").json()
    rfp = (rfp["items"] if isinstance(rfp, dict) else rfp)[0]
    detail = client.get(f"/rfps/{rfp['rfp_ref']}").json()
    cp = next(c for c in detail["checkpoints"] if c["status"] == "pending")
    assert cp["type"] == "column_mapping_review"
    job = client.get(f"/imports/{cp['payload']['import_job_id']}").json()
    assert job["source_text"].startswith("Hi team") and job["valid_row_count"] == 2
    r = client.post(f"/imports/{job['id']}/mapping/decision", json={"reviewer": "alex", "rows": _lanes(job)})
    assert r.json()["status"] == "mapped"
    detail = client.get(f"/rfps/{rfp['rfp_ref']}").json()
    assert [(ln["origin"], ln["destination"]) for ln in detail["lanes"]] == [("MEX", "CDG"), ("DFW", "MEX")]
    lane = client.get(f"/rfps/{rfp['rfp_ref']}/lanes/{detail['lanes'][0]['lane_ref']}").json()
    assert "dangerous goods" in lane["raw_requirements_text"]  # each lane keeps its own words from the text


def test_an_import_with_nothing_to_map_can_be_rejected(client):
    """An import already stuck in review with no columns (from before the upload check) can be rejected."""
    from ai_workflows.tools.imports.service import create_import
    from models.domain.enums import ImportDataset, ImportSource

    job = create_import(b"%PDF-1.4 no table", "letter.pdf", ImportDataset.RFP_LANES, ImportSource.UPLOAD)
    assert job.status == "needs_mapping_review" and job.headers == []
    r = client.post(f"/imports/{job.id}/mapping/decision", json={"reviewer": "alex", "mapping": None, "reject": True})
    assert r.status_code == 200 and r.json()["status"] == "rejected"


def test_max_legs_accepts_1_to_15_only(client):
    body = {"priority": "fewest_legs_then_transit", "changed_by": "alex"}
    for n in (1, 15):
        assert client.put("/settings/route-priority", json={**body, "max_legs": n}).json()["max_legs"] == n
    for n in (0, 16):
        assert client.put("/settings/route-priority", json={**body, "max_legs": n}).status_code == 422


def test_upload_over_the_size_limit_is_refused(client, monkeypatch):
    from models.config.settings import get_settings

    monkeypatch.setenv("MAX_FILE_MB", "0.001")  # ~1 KB
    get_settings.cache_clear()
    r = upload(client, b"origin,destination\n" + b"FRA,JFK\n" * 500, "big.csv", "rfp_lanes")
    assert r.status_code == 413 and "MAX_FILE_MB" in r.json()["detail"]


def test_email_with_an_oversized_attachment_is_held_until_labelled_rfp(client, monkeypatch):
    import base64

    from models.config.settings import get_settings

    monkeypatch.setenv("DEV_EMAIL_INJECTION", "true")
    monkeypatch.setenv("MAX_FILE_MB", "0.001")
    get_settings.cache_clear()
    csv = b"Origin,Destination,Tons\n" + b"FRA,JFK,3\n" * 200
    body = {
        "from_address": "buyer@shipper.test",
        "subject": "RFP for air freight",
        "body_text": "Please quote the attached lanes.",
        "attachments": [
            {"file_name": "lanes.csv", "content_type": "text/csv", "content_b64": base64.b64encode(csv).decode()}
        ],
    }
    assert client.post("/dev/inject-email", json=body).status_code < 300
    item = client.get("/inbox").json()["items"][0]
    assert item["label"] == "needs_review" and item["review_reason"] == "attachment_too_large"

    def rfps():
        r = client.get("/rfps").json()
        return r["items"] if isinstance(r, dict) else r

    assert rfps() == []  # held: no RFP until a person labels it
    r = client.post(f"/inbox/{item['id']}/triage", json={"label": "rfp", "reviewer": "alex"})
    assert r.status_code < 300
    rfps = client.get("/rfps").json()
    assert rfps["items"] if isinstance(rfps, dict) else rfps


def test_lanes_in_the_body_and_a_pdf_table_and_text_are_merged_for_review(client, monkeypatch):
    """The multi-leg sample: 2 lanes in the email body, 4 in a PDF table, 2 in the PDF's text."""
    import base64
    import importlib.util

    from models.config.settings import get_settings

    monkeypatch.setenv("DEV_EMAIL_INJECTION", "true")
    get_settings.cache_clear()
    samples = Path(__file__).resolve().parents[2] / "data" / "samples"
    spec = importlib.util.spec_from_file_location("sample_send", samples / "send.py")
    send = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(send)
    pdf = send.build_multi_leg_pdf()
    subject, _, body = (samples / "rfp_multi_leg_email.txt").read_text().partition("\n\n")
    att = {
        "file_name": pdf.name,
        "content_type": "application/pdf",
        "content_b64": base64.b64encode(pdf.read_bytes()).decode(),
    }
    msg = {
        "from_address": "buyer@shipper.test",
        "subject": subject.removeprefix("Subject: "),
        "body_text": body,
        "attachments": [att],
    }
    assert client.post("/dev/inject-email", json=msg).status_code < 300

    rfps = client.get("/rfps").json()
    rfp = (rfps["items"] if isinstance(rfps, dict) else rfps)[0]
    detail = client.get(f"/rfps/{rfp['rfp_ref']}").json()
    cp = next(c for c in detail["checkpoints"] if c["status"] == "pending")
    if cp["type"] == "shipper_review":  # a new sender is approved first
        r = client.post(
            f"/rfps/{rfp['rfp_ref']}/shipper/decision", json={"action": "approve", "reviewer": "alex", "name": "Acme"}
        )
        assert r.status_code < 300
        detail = client.get(f"/rfps/{rfp['rfp_ref']}").json()
        cp = next(c for c in detail["checkpoints"] if c["status"] == "pending")
    assert cp["type"] == "column_mapping_review"
    job = client.get(f"/imports/{cp['payload']['import_job_id']}").json()
    pairs = [(r[0], r[1]) for r in job["sample_rows"]]
    assert pairs[:4] == [("AMS", "DXB"), ("ATL", "BOG"), ("AMS", "NRT"), ("ATL", "HKG")]  # the PDF table
    assert set(pairs[4:]) == {("ATL", "MEX"), ("AMS", "MEX"), ("AMS", "DFW"), ("ATL", "DXB")}  # body + PDF text
    assert job["extraction"]["lane_sources"] == ["table"] * 4 + ["text"] * 4

    rows = [dict(zip(job["headers"], r, strict=True)) for r in job["sample_rows"]]
    # The fake reads one line at a time; some lanes state their days on the next line.
    days = {("ATL", "MEX"): 5, ("AMS", "MEX"): 12, ("AMS", "DFW"): 18, ("ATL", "DXB"): 35}
    for r in rows:
        r["max_transit_days"] = r["max_transit_days"] or days.get((r["origin"], r["destination"]))
        r["tons"] = r["tons"] or 1
    r = client.post(f"/imports/{job['id']}/mapping/decision", json={"reviewer": "alex", "rows": rows})
    assert r.json()["status"] == "mapped"
    detail = client.get(f"/rfps/{rfp['rfp_ref']}").json()
    assert len(detail["lanes"]) == 8
