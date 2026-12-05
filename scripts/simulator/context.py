"""Read the running app's data over its API to fill scenario placeholders."""

import hashlib
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

PRICEABLE = {"routed", "priced", "quoted"}


class ContextError(RuntimeError):
    pass


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def get(self, path: str) -> Any:
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise ContextError(f"GET {path} -> {e.code}: {e.read().decode()[:200]}") from e
        except urllib.error.URLError as e:
            raise ContextError(f"Can't reach the backend at {self.base} ({e.reason}). Is it running?") from e

    def post(self, path: str, body: dict) -> Any:
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode(),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise ContextError(f"POST {path} -> {e.code}: {e.read().decode()[:300]}") from e
        except urllib.error.URLError as e:
            raise ContextError(f"Can't reach the backend at {self.base} ({e.reason}). Is it running?") from e


@dataclass
class Lane:
    ref: str
    origin: str
    destination: str
    tons: float

    @property
    def price(self) -> int:
        """A stable made-up price per ton (USD) so reruns quote the same numbers."""
        h = int(hashlib.sha256(self.ref.encode()).hexdigest(), 16)
        return 900 + (h % 220) * 10


@dataclass
class AppContext:
    rfp_ref: str | None = None
    shipper_address: str | None = None
    proposal_ref: str | None = None
    lanes: list[Lane] | None = None

    def values(self) -> dict[str, str]:
        today = datetime.now(UTC).date()
        kickoff = today + timedelta(days=3)
        v = {"today": today.isoformat(), "kickoff_time": f"{kickoff.isoformat()} 15:00 UTC"}
        if self.rfp_ref:
            v["rfp_ref"] = self.rfp_ref
        if self.proposal_ref:
            v["proposal_ref"] = self.proposal_ref
        if self.lanes:
            ls = self.lanes
            v["first_lane_ref"] = ls[0].ref
            v["lane_prices"] = "\n".join(f"{x.ref}  {x.origin} -> {x.destination}: {x.price:,} USD per ton" for x in ls)
            # Missing lane: everything except the last lane (at least one lane is always left out).
            v["lane_prices_missing_last"] = (
                "\n".join(f"{x.ref}  {x.origin} -> {x.destination}: {x.price:,} USD per ton" for x in ls[:-1])
                or "(rates to follow)"
            )
            v["missing_lane_ref"] = ls[-1].ref
            v["lane_prices_per_kg"] = "\n".join(
                f"{x.ref}  {x.origin} -> {x.destination}: {x.price / 1000:.2f} USD/kg" for x in ls
            )
            v["lane_prices_no_ref"] = "\n".join(f"{x.origin} -> {x.destination}: {x.price:,} USD per ton" for x in ls)
        return v


def latest_rfp(api: Api, status: str) -> str:
    items = api.get(f"/rfps?status={status}")["items"]
    if not items:
        raise ContextError(f"No RFP is in status '{status}'. Run an RFP that far first, or pass --rfp.")
    return items[0]["rfp_ref"]


def load(api: Api, needs: str, rfp_ref: str | None) -> AppContext:
    if needs == "none":
        return AppContext()
    if rfp_ref is None:
        rfp_ref = latest_rfp(api, "awaiting_shipper" if needs == "proposal" else "awaiting_pricing")
    d = api.get(f"/rfps/{rfp_ref}")
    lanes = [
        Lane(x["lane_ref"], x["origin"], x["destination"], x["tons"])
        for x in d["lanes"]
        if x["status"] in PRICEABLE and x["lane_ref"]
    ]
    ctx = AppContext(rfp_ref=rfp_ref, shipper_address=d["rfp"]["sender_address"], lanes=lanes)
    if needs == "rfp" and not lanes:
        raise ContextError(f"{rfp_ref} has no lanes sent for pricing yet (approve Checkpoint 1 first).")
    if needs == "proposal":
        ctx.proposal_ref = d["rfp"]["proposal_ref"]
        if not ctx.proposal_ref or not d["proposal"] or d["proposal"]["status"] != "sent":
            raise ContextError(f"{rfp_ref} has no sent proposal yet (approve Checkpoint 2 first).")
    return ctx
