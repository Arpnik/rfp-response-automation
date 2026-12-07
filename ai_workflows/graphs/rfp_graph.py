"""The RFP graph (design §7.1). One thread per RFP; the thread ID is the RFP reference (D4).

Human checkpoints and waits for email are LangGraph interrupts (D3); see nodes/_common.py.
"""

from langgraph.graph import END, START, StateGraph

from ai_workflows.nodes.answer_shipper import answer_shipper
from ai_workflows.nodes.await_pricing_replies import await_pricing_replies
from ai_workflows.nodes.await_shipper_reply import await_shipper_reply
from ai_workflows.nodes.classify_shipper_reply import classify_shipper_reply
from ai_workflows.nodes.create_lane_references import create_lane_references
from ai_workflows.nodes.create_proposal_reference import create_proposal_reference
from ai_workflows.nodes.discover_shipper import discover_shipper
from ai_workflows.nodes.draft_quote import draft_quote, quote_approval
from ai_workflows.nodes.ingest import ingest
from ai_workflows.nodes.kickoff_and_persist import kickoff_and_persist, kickoff_approval
from ai_workflows.nodes.parse_pricing_replies import check_all_lanes_priced, parse_pricing_replies
from ai_workflows.nodes.parse_requirements import parse_requirements
from ai_workflows.nodes.plan_routes import plan_routes, route_plan_approval
from ai_workflows.nodes.pricing_review import pricing_review
from ai_workflows.nodes.record_rejection import record_rejection
from ai_workflows.nodes.request_clarification import request_clarification
from ai_workflows.nodes.send_pricing_followup import send_pricing_followup
from ai_workflows.nodes.send_pricing_requests import send_pricing_requests
from ai_workflows.nodes.send_quote import send_quote
from models.workflow.state import RfpWorkflowState


def _branch(state: RfpWorkflowState) -> str:
    return state.branch or "next"


def build_graph() -> StateGraph:
    g = StateGraph(RfpWorkflowState)
    nodes = {
        "ingest": ingest,
        "discover_shipper": discover_shipper,
        "parse_requirements": parse_requirements,
        "plan_routes": plan_routes,
        "route_plan_approval": route_plan_approval,
        "create_lane_references": create_lane_references,
        "send_pricing_requests": send_pricing_requests,
        "await_pricing_replies": await_pricing_replies,
        "parse_pricing_replies": parse_pricing_replies,
        "check_all_lanes_priced": check_all_lanes_priced,
        "send_pricing_followup": send_pricing_followup,
        "pricing_review": pricing_review,
        "create_proposal_reference": create_proposal_reference,
        "draft_quote": draft_quote,
        "quote_approval": quote_approval,
        "send_quote": send_quote,
        "await_shipper_reply": await_shipper_reply,
        "classify_shipper_reply": classify_shipper_reply,
        "request_clarification": request_clarification,
        "answer_shipper": answer_shipper,
        "record_rejection": record_rejection,
        "kickoff_and_persist": kickoff_and_persist,
        "kickoff_approval": kickoff_approval,
    }
    for name, fn in nodes.items():
        g.add_node(name, fn)

    g.add_edge(START, "ingest")
    g.add_conditional_edges("ingest", _branch, {"next": "discover_shipper", "end": END})
    g.add_conditional_edges("discover_shipper", _branch, {"next": "parse_requirements", "end": END})
    g.add_edge("parse_requirements", "plan_routes")  # [requirement_confirmation] inside
    g.add_edge("plan_routes", "route_plan_approval")  # [lane_override] inside
    g.add_conditional_edges(
        "route_plan_approval",
        _branch,  # CHECKPOINT 1
        {"next": "create_lane_references", "replan": "plan_routes", "end": END},
    )
    g.add_edge("create_lane_references", "send_pricing_requests")
    g.add_edge("send_pricing_requests", "await_pricing_replies")
    g.add_conditional_edges(
        "await_pricing_replies",
        _branch,
        {"parse": "parse_pricing_replies", "followup": "send_pricing_followup", "pricing_review": "pricing_review"},
    )
    g.add_edge("parse_pricing_replies", "check_all_lanes_priced")
    g.add_conditional_edges(
        "check_all_lanes_priced",
        _branch,
        {"wait": "await_pricing_replies", "pricing_review": "pricing_review", "complete": "create_proposal_reference"},
    )
    g.add_conditional_edges(
        "send_pricing_followup",
        _branch,
        {"wait": "await_pricing_replies", "pricing_review": "pricing_review", "check": "check_all_lanes_priced"},
    )
    g.add_conditional_edges(
        "pricing_review",
        _branch,  # a partial save goes back to waiting for the lanes left open
        {"check": "check_all_lanes_priced", "wait": "await_pricing_replies"},
    )
    g.add_edge("create_proposal_reference", "draft_quote")
    g.add_edge("draft_quote", "quote_approval")
    g.add_conditional_edges(
        "quote_approval",
        _branch,  # CHECKPOINT 2
        {"send": "send_quote", "redraft": "draft_quote", "end": END},
    )
    g.add_edge("send_quote", "await_shipper_reply")
    g.add_conditional_edges(
        "await_shipper_reply", _branch, {"classify": "classify_shipper_reply", "wait": "await_shipper_reply"}
    )
    g.add_conditional_edges(
        "classify_shipper_reply",
        _branch,
        {
            "wait": "await_shipper_reply",
            "clarify": "request_clarification",
            "question": "answer_shipper",
            "reject": "record_rejection",
            "accept": "kickoff_and_persist",
        },
    )
    g.add_edge("request_clarification", "await_shipper_reply")
    g.add_edge("answer_shipper", "await_shipper_reply")
    g.add_edge("record_rejection", END)
    g.add_edge("kickoff_and_persist", "kickoff_approval")
    g.add_edge("kickoff_approval", END)
    return g
