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
