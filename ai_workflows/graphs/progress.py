"""Where an RFP is in the workflow: stages for the pipeline view, nodes and edges for the flowchart.

Pure function over what is already recorded: the RFP's agent_step rows, its pending checkpoints, the
RFP's waiting_on flag, and the LangGraph thread status (which node runs next, or failed). No I/O here.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from typing import Any

from models.api.response.rfp_progress import EdgeView, NodeView, ProgressStatus, RfpProgressResponse, StageView
from models.domain.enums import CheckpointType

# (key, label, graph nodes) in workflow order.
STAGES: list[tuple[str, str, list[str]]] = [
    ("intake", "Intake", ["ingest"]),
    ("shipper", "Shipper review", ["discover_shipper"]),
    ("requirements", "Requirements", ["parse_requirements"]),
    ("routing", "Route planning", ["plan_routes"]),
    ("route_approval", "Route approval", ["route_plan_approval"]),
    (
        "pricing",
        "Pricing",
        [
            "create_lane_references",
            "send_pricing_requests",
            "await_pricing_replies",
            "parse_pricing_replies",
            "check_all_lanes_priced",
            "send_pricing_followup",
            "pricing_review",
        ],
    ),
    ("quote", "Quote & send", ["create_proposal_reference", "draft_quote", "quote_approval", "send_quote"]),
    (
        "shipper_reply",
        "Shipper decision",
        [
            "await_shipper_reply",
            "classify_shipper_reply",
            "request_clarification",
            "answer_shipper",
            "record_rejection",
        ],
    ),
    ("kickoff", "Kickoff", ["kickoff_and_persist", "kickoff_approval"]),
]

NODE_LABELS = {
    "ingest": "Import file & map columns",
    "discover_shipper": "Match sender to shipper",
    "parse_requirements": "Parse requirements",
    "plan_routes": "Plan routes",
    "route_plan_approval": "Approve route plan (CP1)",
    "create_lane_references": "Register lane references",
    "send_pricing_requests": "Email pricing team",
    "await_pricing_replies": "Wait for prices",
    "parse_pricing_replies": "Read pricing reply",
    "check_all_lanes_priced": "All lanes priced?",
    "send_pricing_followup": "Pricing follow-up",
    "pricing_review": "Pricing review",
    "create_proposal_reference": "Create proposal reference",
    "draft_quote": "Draft quote",
    "quote_approval": "Approve quote (CP2)",
    "send_quote": "Email quote to shipper",
    "await_shipper_reply": "Wait for shipper",
    "classify_shipper_reply": "Classify shipper reply",
    "request_clarification": "Ask for clarification",
    "answer_shipper": "Answer shipper question",
    "record_rejection": "Record rejection",
    "kickoff_and_persist": "Store proposal & plan kickoff",
    "kickoff_approval": "Approve kickoff invite",
}
CHECKPOINT_NODES = {"route_plan_approval", "quote_approval", "pricing_review", "kickoff_approval"}
WAIT_NODES = {"await_pricing_replies", "await_shipper_reply"}
# Steps recorded under a helper name belong to a graph node.
NODE_ALIASES = {"column_mapper": "ingest"}

CHECKPOINT_STAGE = {
    CheckpointType.COLUMN_MAPPING_REVIEW: "intake",
    CheckpointType.SHIPPER_REVIEW: "shipper",
    CheckpointType.REQUIREMENT_CONFIRMATION: "requirements",
    CheckpointType.TRANSIT_TABLE_REQUIRED: "routing",
    CheckpointType.LANE_OVERRIDE: "routing",
    CheckpointType.ROUTE_PLAN_APPROVAL: "route_approval",
    CheckpointType.PRICING_REVIEW: "pricing",
    CheckpointType.QUOTE_APPROVAL: "quote",
    CheckpointType.CLARIFICATION_APPROVAL: "shipper_reply",
    CheckpointType.ANSWER_SHIPPER: "shipper_reply",
    CheckpointType.KICKOFF_APPROVAL: "kickoff",
}
LOOP_NODES = {"pricing": {"send_pricing_followup"}, "shipper_reply": {"request_clarification", "answer_shipper"}}

NODE_STAGE = {n: key for key, _, nodes in STAGES for n in nodes}
OUTCOMES = {"accepted": "accepted", "rejected": "rejected", "blocked": "blocked", "closed": "closed"}


@dataclass
class StepInfo:
    id: int
    node: str
    action: str
    status: str
    created_at: datetime | None
    reasoning: str = ""
    output: dict[str, Any] | None = None


@dataclass
class PendingCheckpoint:
    id: int
    type: str
    human_action: str


@dataclass
class ProgressInput:
    rfp_ref: str
    rfp_status: str
    waiting_on: str | None
    graph: dict[str, Any]  # WorkflowRunner.status(): started, next, finished, outcome
    steps: list[StepInfo]
    pending: list[PendingCheckpoint] = field(default_factory=list)
    edges: list[tuple[str, str, str | None]] = field(default_factory=list)
    summaries: dict[str, str] = field(default_factory=dict)  # stage key -> one-line summary


def _node_of(step: StepInfo) -> str | None:
    node = NODE_ALIASES.get(step.node, step.node)
    return node if node in NODE_STAGE else None


def build_progress(inp: ProgressInput) -> RfpProgressResponse:
    steps = sorted(inp.steps, key=lambda s: s.id)
    graph_steps = [(s, n) for s in steps if (n := _node_of(s))]
    visits = Counter(n for _, n in graph_steps)
    last_at: dict[str, datetime | None] = {}
    first_at: dict[str, datetime | None] = {}
    for s, n in graph_steps:
        first_at.setdefault(n, s.created_at)
        last_at[n] = s.created_at

    started = bool(inp.graph.get("started")) or bool(steps)
    finished = bool(inp.graph.get("finished")) and bool(inp.graph.get("started"))
    nxt = list(inp.graph.get("next") or [])
    errors = [s for s in steps if s.status == "error"]
    current: str | None = None
    if not finished:
        current = next((n for n in nxt if n in NODE_STAGE), None)
        if current is None and inp.waiting_on == "error" and errors:
            failed = (errors[-1].output or {}).get("failed_node")
            current = failed if failed in NODE_STAGE else None
    outcome = OUTCOMES.get(inp.rfp_status)

    def live_status() -> ProgressStatus:
        if inp.waiting_on == "error":
            return "error"
        if inp.waiting_on == "human":
            return "waiting_human"
        if inp.waiting_on in ("pricing", "shipper"):
            return "waiting_reply"
        return "running"

    # The node where a finished run ended early: blocked sender, closed RFP, quote not sent.
    stopped_at = graph_steps[-1][1] if finished and outcome not in ("accepted", "rejected") and graph_steps else None

    nodes: list[NodeView] = []
    node_status: dict[str, ProgressStatus] = {}
    for _, _, stage_nodes in STAGES:
        for n in stage_nodes:
            st: ProgressStatus
            if n == current:
                st = live_status()
            elif n == stopped_at:
                st = "stopped"
            elif visits[n]:
                st = "done"
            else:
                st = "skipped" if finished else "pending"
            node_status[n] = st
            kind = "checkpoint" if n in CHECKPOINT_NODES else "wait" if n in WAIT_NODES else "task"
            nodes.append(
                NodeView(
                    id=n,
                    label=NODE_LABELS.get(n, n),
                    stage=NODE_STAGE[n],
                    status=st,
                    visits=visits[n],
                    last_at=last_at.get(n),
                    kind=kind,
                )
            )

    # Edges: the graph's own edges; "taken" when the run moved from one node to the next.
    walked: set[tuple[str, str]] = set()
    order = [n for _, n in graph_steps]
    collapsed = [n for i, n in enumerate(order) if i == 0 or order[i - 1] != n]
    walked.update(pairwise(collapsed))
    if collapsed:
        walked.add(("__start__", collapsed[0]))
    if finished and collapsed:
        walked.add((collapsed[-1], "__end__"))
    edges = [
        EdgeView(source=a, target=b, label=label, taken=(a, b) in walked)
        for a, b, label in inp.edges
        if a != b  # self-loops (wait again) are shown as a visit count instead
    ]

    stage_keys = [k for k, _, _ in STAGES]
    cur_idx = stage_keys.index(NODE_STAGE[current]) if current else None
    pending_by_stage: dict[str, list[PendingCheckpoint]] = {}
    for cp in inp.pending:
        stage = CHECKPOINT_STAGE.get(CheckpointType(cp.type)) if cp.type in CheckpointType._value2member_map_ else None
        if stage:
            pending_by_stage.setdefault(stage, []).append(cp)
    error_text = None
    if inp.waiting_on == "error" and errors:
        error_text = (errors[-1].output or {}).get("error") or errors[-1].reasoning

    stages: list[StageView] = []
    for idx, (key, label, stage_nodes) in enumerate(STAGES):
        reached = any(visits[n] for n in stage_nodes)
        status: ProgressStatus
        if cur_idx is not None and idx == cur_idx:
            status = node_status[current] if current else "running"
        elif finished:
            status = "stopped" if stopped_at in stage_nodes else "done" if reached else "skipped"
        elif cur_idx is not None and idx < cur_idx:
            status = "done" if reached else "skipped"
        elif cur_idx is None and not started:
            status = "pending"
        elif cur_idx is None:
            status = "done" if reached else "pending"
        else:
            status = "pending"
        cps = pending_by_stage.get(key, [])
        if cps and status != "error":
            status = "waiting_human"
        times = [t for n in stage_nodes for t in (first_at.get(n), last_at.get(n)) if t]
        loops = sum(1 for s, n in graph_steps if n in LOOP_NODES.get(key, set()) and s.action == "send_email")
        stages.append(
            StageView(
                key=key,
                label=label,
                status=status,
                summary=inp.summaries.get(key),
                blocker="; ".join(cp.human_action for cp in cps) or None,
                error=error_text if status == "error" else None,
                started_at=min(times) if times else None,
                updated_at=max(times) if times else None,
                step_count=sum(visits[n] for n in stage_nodes),
                loops=loops,
                nodes=stage_nodes,
                checkpoint_ids=[cp.id for cp in cps],
            )
        )

    current_stage = NODE_STAGE[current] if current else None
    if current_stage is None:
        current_stage = next((st.key for st in stages if st.status in ("waiting_human", "error")), None)
    return RfpProgressResponse(
        rfp_ref=inp.rfp_ref,
        current_stage=current_stage,
        current_node=current,
        finished=finished,
        outcome=outcome,
        stages=stages,
        nodes=nodes,
        edges=edges,
    )
