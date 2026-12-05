"""Drive the running backend with simulator scenarios (inject transport, fake Claude)."""

import argparse
from pathlib import Path

import pytest

from scripts.simulator import __main__ as sim
from scripts.simulator import context
from scripts.simulator.scenario import all_scenarios, render, suites

DATA = Path(__file__).resolve().parents[2] / "data" / "Air_Freight_RFP_Mock_Data.xlsx"


def test_every_scenario_parses_and_renders():
    scenarios = all_scenarios()
    assert len(scenarios) == 16
    assert {n.split("/")[0] for n in scenarios} == {"pricing", "shipper", "other"}
    assert all(n.startswith("pricing/") for n, s in scenarios.items() if s.sender == "pricing")
    ctx = context.AppContext(
        rfp_ref="RFP-AB2C",
        proposal_ref="PRP-XY34",
        shipper_address="m@x.test",
        lanes=[context.Lane("RFP-AB2C-L01", "MEX", "CDG", 12.3), context.Lane("RFP-AB2C-L02", "DFW", "MEX", 36.2)],
    )
    for sc in scenarios.values():
        render(sc.subject + sc.body, ctx.values())  # every placeholder has a value
    for items in suites().values():
        assert all(i in scenarios for i in items)


@pytest.fixture
def run(client, monkeypatch):
    def get(self, path):
        r = client.get(path)
        assert r.status_code == 200, r.text
        return r.json()

    def post(self, path, body):
        r = client.post(path, json=body)
        assert r.status_code == 200, r.text
        return r.json()

    monkeypatch.setattr(context.Api, "get", get)
    monkeypatch.setattr(context.Api, "post", post)
    scenarios = all_scenarios()

    def _run(name, rfp=None):
        sim.run_one(
            scenarios[name], argparse.Namespace(rfp=rfp, via="inject", dry_run=False), context.Api("http://test")
        )

    return _run


def pending(client, ref):
    return [c for c in client.get(f"/rfps/{ref}").json()["checkpoints"] if c["status"] == "pending"]


def decide(client, ref, cp, decision, status="approved"):
    r = client.post(
        f"/rfps/{ref}/checkpoints/{cp['id']}/decision",
        json={"status": status, "reviewer": "alex", "decision": decision},
    )
    assert r.status_code == 200, r.text


def test_simulated_rfp_to_acceptance(client, run):
    client.post(
        "/imports",
        files={"file": (DATA.name, DATA.read_bytes())},
        data={"dataset": "transit_table", "sheet": "Transit Table"},
    )
    run("shipper/new_rfp")
    ref = client.get("/rfps").json()["items"][0]["rfp_ref"]
    client.post(f"/rfps/{ref}/shipper/decision", json={"action": "approve", "reviewer": "alex"})
    cps = pending(client, ref)
    if cps[0]["type"] == "lane_override":
        decide(
            client,
            ref,
            cps[0],
            {"lanes": {str(x["lane_id"]): {"action": "decline"} for x in cps[0]["payload"]["lanes"]}},
        )
        cps = pending(client, ref)
    assert cps[0]["type"] == "route_plan_approval"
    decide(client, ref, cps[0], {"action": "approve"})

    run("pricing/missing_lane", ref)
    pricing = client.get(f"/rfps/{ref}").json()["pricing"]
    assert len(pricing["missing"]) == 1 and pricing["priced"] >= 1
    run("pricing/with_reference", ref)
    cps = pending(client, ref)
    assert cps[0]["type"] == "quote_approval"
    decide(client, ref, cps[0], {"action": "approve"})

    run("other/price_question_marketing", ref)  # D10: not linked to the proposal
    assert client.get(f"/rfps/{ref}/proposal").json()["status"] == "sent"
    inbox = client.get("/inbox?label=needs_review").json()["items"]
    assert any("Question about" in i["subject"] for i in inbox)

    run("shipper/accept", ref)
    assert client.get(f"/rfps/{ref}/proposal").json()["status"] == "accepted"
    assert pending(client, ref)[0]["type"] == "kickoff_approval"


def test_simulated_inbox_scenarios(client, run):
    run("other/marketing")
    run("other/rfp_spf_fail")
    labels = {i["subject"]: i["label"] for i in client.get("/inbox").json()["items"]}
    assert labels["20% off freight software this week only"] == "other"
    ref = client.get("/rfps").json()["items"][0]["rfp_ref"]
    review = next(c for c in pending(client, ref) if c["type"] == "shipper_review")
    assert any("SPF" in w for w in review["payload"]["warnings"])
