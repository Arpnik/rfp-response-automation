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
    r = client.put("/settings/route-priority", json={"priority": "transit_then_fewest_legs", "max_legs": 3,
                                                     "changed_by": "alex"}).json()
    assert r["priority"] == "transit_then_fewest_legs" and r["max_legs"] == 3 and r["changed_by"] == "alex"
    assert client.put("/settings/route-priority", json={"priority": "lowest_cost", "max_legs": 2,
                                                        "changed_by": "alex"}).status_code == 422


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
    r = client.post(f"/rfps/{ref}/checkpoints/{decided['id']}/decision",
                    json={"status": "approved", "reviewer": "x", "decision": {}})
    assert r.status_code == 409
    shippers = client.get("/shippers").json()["items"]
    assert shippers[0]["status"] == "active" and shippers[0]["addresses"][0]["match_source"] == "approved"
