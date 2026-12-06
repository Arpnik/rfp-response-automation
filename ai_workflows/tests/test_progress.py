"""Stage pipeline and flowchart status (build_progress) for errors, early stops, and rejections."""

from datetime import UTC, datetime

from ai_workflows.graphs.progress import STAGES, PendingCheckpoint, ProgressInput, StepInfo, build_progress

T = datetime(2026, 12, 5, tzinfo=UTC)
EDGES = [
    ("__start__", "ingest", None),
    ("ingest", "discover_shipper", "next"),
    ("discover_shipper", "parse_requirements", "next"),
    ("discover_shipper", "__end__", "end"),
    ("classify_shipper_reply", "record_rejection", "reject"),
    ("record_rejection", "__end__", None),
]


def steps(*nodes, status="done"):
    return [StepInfo(id=i, node=n, action="x", status=status, created_at=T) for i, n in enumerate(nodes, 1)]


def stages(pg):
    return {s.key: s.status for s in pg.stages}


def test_not_started_is_all_pending():
    pg = build_progress(ProgressInput("RFP-A", "received", None, {"started": False}, []))
    assert set(stages(pg).values()) == {"pending"} and pg.current_stage is None


def test_error_names_the_failing_stage():
    st = [
        *steps("ingest", "discover_shipper", "parse_requirements", "plan_routes", "route_plan_approval"),
        StepInfo(
            id=99,
            node="runner",
            action="error",
            status="error",
            created_at=T,
            reasoning="paused",
            output={"failed_node": "send_pricing_requests", "error": "EmailSendError: no mailbox"},
        ),
    ]
    graph = {"started": True, "next": ["send_pricing_requests"], "finished": False}
    pg = build_progress(ProgressInput("RFP-B", "in_progress", "error", graph, st))
    assert pg.current_stage == "pricing" and pg.current_node == "send_pricing_requests"
    pricing = next(s for s in pg.stages if s.key == "pricing")
    assert pricing.status == "error" and pricing.error == "EmailSendError: no mailbox"
    assert stages(pg)["route_approval"] == "done" and stages(pg)["quote"] == "pending"
    assert next(n for n in pg.nodes if n.id == "send_pricing_requests").status == "error"


def test_blocked_sender_stops_at_shipper_review():
    graph = {"started": True, "next": [], "finished": True}
    pg = build_progress(
        ProgressInput("RFP-C", "blocked", None, graph, steps("ingest", "discover_shipper"), edges=EDGES)
    )
    assert pg.finished and pg.outcome == "blocked"
    assert stages(pg)["shipper"] == "stopped" and stages(pg)["intake"] == "done"
    assert stages(pg)["kickoff"] == "skipped"
    taken = {(e.source, e.target) for e in pg.edges if e.taken}
    assert ("ingest", "discover_shipper") in taken and ("discover_shipper", "__end__") in taken


def test_rejection_finishes_without_kickoff():
    nodes = [n for _, _, ns in STAGES[:8] for n in ns if n not in ("pricing_review", "send_pricing_followup")]
    graph = {"started": True, "next": [], "finished": True}
    pg = build_progress(ProgressInput("RFP-D", "rejected", None, graph, steps(*nodes), edges=EDGES))
    assert pg.outcome == "rejected" and stages(pg)["shipper_reply"] == "done" and stages(pg)["kickoff"] == "skipped"


def test_pending_checkpoint_marks_its_stage_as_a_blocker():
    graph = {"started": True, "next": ["ingest"], "finished": False}
    pg = build_progress(
        ProgressInput(
            "RFP-E",
            "received",
            "human",
            graph,
            steps("ingest", status="waiting_for_human"),
            pending=[PendingCheckpoint(7, "column_mapping_review", "Confirm the column mapping")],
        )
    )
    intake = next(s for s in pg.stages if s.key == "intake")
    assert intake.status == "waiting_human" and intake.blocker == "Confirm the column mapping"
    assert intake.checkpoint_ids == [7]


def test_follow_ups_are_counted_as_loops():
    st = [
        *steps("ingest", "discover_shipper"),
        StepInfo(id=50, node="send_pricing_followup", action="send_email", status="done", created_at=T),
        StepInfo(id=51, node="send_pricing_followup", action="send_email", status="done", created_at=T),
    ]
    graph = {"started": True, "next": ["await_pricing_replies"], "finished": False}
    pg = build_progress(ProgressInput("RFP-F", "awaiting_pricing", "pricing", graph, st))
    pricing = next(s for s in pg.stages if s.key == "pricing")
    assert pricing.loops == 2 and pricing.status == "waiting_reply"
