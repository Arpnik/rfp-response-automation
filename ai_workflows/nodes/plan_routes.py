"""plan_routes (deterministic), lane_override, and CHECKPOINT 1: route_plan_approval (design §7.1, §12)."""

from sqlmodel import col, delete

from ai_workflows.nodes._common import consume_if_open, resuming, wait_for_human
from ai_workflows.observability.langfuse_client import emit_span
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import active_lanes, lanes_for, one, routes_for, routing_settings
from ai_workflows.tools.routing.engine import route_lane
from ai_workflows.tools.routing.graph import GraphSnapshot
from ai_workflows.tools.routing.transit import current_graph
from models.db.tables import Lane, RouteRow
from models.domain.enums import Actor, CheckpointType, LaneStatus, Service
from models.domain.routing import LaneRequest, Route
from models.workflow.state import RfpWorkflowState


def _route_row(lane_id: int, r: Route, selected: bool, rule: str, priority: str, max_legs: int) -> RouteRow:
    return RouteRow(
        lane_id=lane_id,
        total_transit_days=r.total_transit_days,
        legs=[leg.model_dump(mode="json") for leg in r.legs],
        path=r.path,
        services_met=[x.value for x in r.services_met],
        services_unmet=[x.value for x in r.services_unmet],
        within_max_transit=r.within_max_transit,
        selected=selected,
        rule_applied=rule,
        priority_setting=priority,
        max_legs_setting=max_legs,
    )


def plan_routes(state: RfpWorkflowState) -> dict:
    # Lane override already pending: we're resuming after the human decided.
    payload = resuming(state, CheckpointType.LANE_OVERRIDE)
    if payload is None:
        while True:
            graph = current_graph()  # in memory; built from the DB at app start, updated on upload
            if not graph.empty:
                consume_if_open(state, CheckpointType.TRANSIT_TABLE_REQUIRED)
                break
            wait_for_human(
                state,
                CheckpointType.TRANSIT_TABLE_REQUIRED,
                {},
                node="plan_routes",
                reasoning="No valid transit table is loaded, so no lane can be routed.",
            )
        infeasible = _plan_all(state, graph)
        if not infeasible:
            return {"branch": "next"}
        payload = {"lanes": infeasible}
    decision = wait_for_human(
        state,
        CheckpointType.LANE_OVERRIDE,
        payload,
        node="plan_routes",
        reasoning=f"{len(payload['lanes'])} lane(s) have no feasible route.",
    )
    _apply_overrides(state, decision, payload)
    return {"branch": "next"}


def _plan_all(state: RfpWorkflowState, graph: GraphSnapshot) -> list[dict]:
    with session_scope() as s:
        settings = routing_settings(s)
        lanes = [
            (ln.id, ln.lane_ref, ln.origin, ln.destination, ln.max_transit_days, ln.parsed_requirements)
            for ln in active_lanes(s, state.rfp_id)
        ]
    infeasible = []
    for lane_id, ref, o, d, max_days, services in lanes:
        req = LaneRequest(
            origin=o, destination=d, max_transit_days=max_days, required_services=[Service(x) for x in services]
        )
        plan = route_lane(graph.adjacency, req, settings)
        with session_scope() as s:
            s.exec(delete(RouteRow).where(col(RouteRow.lane_id) == lane_id))
            selected_id = None
            ids = {}
            for r in plan.candidates:
                row = _route_row(
                    lane_id, r, r is plan.selected, plan.rule_applied, settings.priority.value, settings.max_legs
                )
                s.add(row)
                s.flush()
                ids[r.path] = row.id
                if r is plan.selected:
                    selected_id = row.id
            lane = one(s, Lane, lane_id)
            lane.status = LaneStatus.ROUTED if plan.feasible else LaneStatus.INFEASIBLE
        out = {
            "selected": plan.selected.path if plan.selected else None,
            "total_transit_days": plan.selected.total_transit_days if plan.selected else None,
            "candidates": len(plan.candidates),
            "rule": plan.rule_applied,
        }
        emit_span("routing_engine", input=req.model_dump(mode="json"), output=out, metadata={"lane_ref": ref})
        record_step(
            "plan_routes",
            "route_lane",
            source_ref=(
                f"transit_graph:{graph.flight_count} flights from import(s) "
                f"{', '.join(f'#{t}' for t in graph.tables)}; lane:{ref}"
            ),
            thread_ref=state.rfp_ref,
            lane_ref=ref,
            reasoning=(
                f"Selected {plan.selected.path} ({plan.selected.total_transit_days} days) by rule: {plan.rule_applied}."
                if plan.selected is not None
                else f"Infeasible: {plan.infeasible_reason}"
            ),
            input_snapshot=req.model_dump(mode="json"),
            output={**out, "route_id": selected_id},
        )
        if not plan.feasible:
            infeasible.append(
                {
                    "lane_id": lane_id,
                    "lane_ref": ref,
                    "origin": o,
                    "destination": d,
                    "max_transit_days": max_days,
                    "services": services,
                    "reason": plan.infeasible_reason,
                    "nearest_partial": [
                        {
                            "route_id": ids.get(r.path),
                            "path": r.path,
                            "total_transit_days": r.total_transit_days,
                            "services_unmet": [x.value for x in r.services_unmet],
                            "within_max_transit": r.within_max_transit,
                        }
                        for r in plan.nearest_partial
                    ],
                }
            )
    return infeasible


def _apply_overrides(state: RfpWorkflowState, decision: dict, payload: dict) -> None:
    reviewer = decision.get("_decided_by") or "reviewer"
    choices: dict = decision.get("lanes", {})
    summary = []
    with session_scope() as s:
        for item in payload["lanes"]:
            lane = one(s, Lane, item["lane_id"])
            choice = choices.get(str(lane.id), {"action": "decline"})
            if choice.get("action") == "accept_partial" and choice.get("route_id"):
                for r in routes_for(s, lane.id):
                    r.selected = r.id == int(choice["route_id"])
                    if r.selected:
                        r.chosen_by = "human"
                lane.status = LaneStatus.ROUTED
                summary.append(f"{lane.lane_ref}: accepted partial route {choice['route_id']}")
            else:
                lane.status = LaneStatus.DECLINED
                lane.decline_reason = choice.get("reason") or item["reason"]
                summary.append(f"{lane.lane_ref}: declined")
    record_step(
        "plan_routes",
        "human_lane_override",
        actor=Actor.HUMAN,
        source_ref=f"human:{reviewer}",
        thread_ref=state.rfp_ref,
        reasoning="; ".join(summary) or "No changes.",
        output={"lanes": choices},
    )


def _auto_approve_route_plan(state: RfpWorkflowState, lanes: list[dict]) -> dict:
    """Auto mode: every lane is cleanly routed, so the plan goes ahead without waiting for a person."""
    record_step(
        "route_plan_approval",
        "auto_approve",
        source_ref="setting:auto_approve_route_plan",
        thread_ref=state.rfp_ref,
        reasoning=(
            f"Auto mode is on and all {len(lanes)} lane(s) have a route meeting every requested service and the "
            "maximum transit time, so the route plan was approved without a human review."
        ),
        output={"routes": {str(x["lane_id"]): x["route_id"] for x in lanes}},
    )
    return {"branch": "next", "selected_route_ids": {str(x["lane_id"]): x["route_id"] for x in lanes}}


def route_plan_approval(state: RfpWorkflowState) -> dict:
    """CHECKPOINT 1. Approve, edit a route, decline a lane, or re-plan after changing routing settings."""
    payload = resuming(state, CheckpointType.ROUTE_PLAN_APPROVAL)
    if payload is None:
        with session_scope() as s:
            settings = routing_settings(s)
            lanes = []
            clean = True  # every lane routed by the agent, meeting all its services and its deadline
            for ln in lanes_for(s, state.rfp_id):
                sel = next((r for r in routes_for(s, ln.id) if r.selected), None)
                clean = clean and (
                    ln.status == LaneStatus.ROUTED
                    and sel is not None
                    and sel.chosen_by == "agent"
                    and not sel.services_unmet
                    and sel.within_max_transit
                )
                lanes.append(
                    {
                        "lane_id": ln.id,
                        "lane_ref": ln.lane_ref,
                        "origin": ln.origin,
                        "destination": ln.destination,
                        "status": ln.status,
                        "services": ln.parsed_requirements,
                        "route_id": sel.id if sel else None,
                        "path": sel.path if sel else None,
                        "total_transit_days": sel.total_transit_days if sel else None,
                        "services_unmet": sel.services_unmet if sel else [],
                        "decline_reason": ln.decline_reason,
                    }
                )
        payload = {"lanes": lanes, "priority": settings.priority.value, "max_legs": settings.max_legs}
        if settings.auto_approve_route_plan and clean and lanes:
            return _auto_approve_route_plan(state, lanes)
    routed = sum(1 for x in payload["lanes"] if x["route_id"])
    decision = wait_for_human(
        state,
        CheckpointType.ROUTE_PLAN_APPROVAL,
        payload,
        node="route_plan_approval",
        reasoning=f"{routed} lane(s) routed, {len(payload['lanes']) - routed} declined.",
    )
    reviewer = decision.get("_decided_by") or "reviewer"
    if decision.get("action") == "replan":
        record_step(
            "route_plan_approval",
            "human_replan",
            actor=Actor.HUMAN,
            source_ref=f"human:{reviewer}",
            thread_ref=state.rfp_ref,
            reasoning="Reviewer asked to re-plan with the current routing settings.",
        )
        with session_scope() as s:
            for ln in lanes_for(s, state.rfp_id):
                if ln.status in (LaneStatus.ROUTED, LaneStatus.INFEASIBLE):
                    ln.status = LaneStatus.PARSED
        return {"branch": "replan"}
    if decision.get("action") == "reject":
        record_step(
            "route_plan_approval",
            "human_reject",
            actor=Actor.HUMAN,
            source_ref=f"human:{reviewer}",
            thread_ref=state.rfp_ref,
            reasoning=decision.get("notes") or "Reviewer closed the RFP at CP1.",
        )
        return {"branch": "end", "outcome": "closed_at_route_plan"}
    edits = []
    with session_scope() as s:
        for lane_id, route_id in (decision.get("routes") or {}).items():
            for r in routes_for(s, int(lane_id)):
                r.selected = r.id == int(route_id)
                if r.selected:
                    r.chosen_by = "human"
            lane = one(s, Lane, int(lane_id))
            lane.status = LaneStatus.ROUTED
            edits.append(f"{lane.lane_ref} → route {route_id}")
        for lane_id in decision.get("decline") or []:
            lane = one(s, Lane, int(lane_id))
            lane.status = LaneStatus.DECLINED
            lane.decline_reason = "Declined by reviewer at Checkpoint 1"
            edits.append(f"{lane.lane_ref} declined")
        selected = {
            str(ln.id): r.id
            for ln in lanes_for(s, state.rfp_id)
            for r in routes_for(s, ln.id)
            if r.selected and ln.status == LaneStatus.ROUTED
        }
    record_step(
        "route_plan_approval",
        "human_approve",
        actor=Actor.HUMAN,
        source_ref=f"human:{reviewer}",
        thread_ref=state.rfp_ref,
        reasoning=(decision.get("notes") or "Approved the route plan.")
        + (f" Edits: {'; '.join(edits)}." if edits else ""),
        output={"edits": edits},
    )
    if not selected:
        return {"branch": "end", "outcome": "no_routable_lanes"}
    return {"branch": "next", "selected_route_ids": selected}
