"""GET /rfps/{rfp_ref}/progress: where an RFP is in the workflow, for the stage pipeline and flowchart."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

ProgressStatus = Literal[
    "pending",  # not reached yet
    "running",  # the agent is working on it now
    "waiting_human",  # paused at a checkpoint: a blocker for a person
    "waiting_reply",  # waiting for an email from the pricing team or the shipper
    "done",
    "error",  # the run stopped here on an error; Retry resumes it
    "stopped",  # the run ended here early (sender blocked, RFP closed, quote not sent)
    "skipped",  # never reached because the run ended earlier
]


class StageView(BaseModel):
    key: str
    label: str
    status: ProgressStatus
    summary: str | None = None
    blocker: str | None = None  # what a person needs to do, when status is waiting_human
    error: str | None = None  # the error message, when status is error
    started_at: datetime | None = None
    updated_at: datetime | None = None
    step_count: int = 0
    loops: int = 0  # follow-ups (pricing) or clarifications and answers (shipper decision)
    nodes: list[str]
    checkpoint_ids: list[int] = []


class NodeView(BaseModel):
    id: str
    label: str
    stage: str
    status: ProgressStatus
    visits: int = 0
    last_at: datetime | None = None
    kind: Literal["task", "checkpoint", "wait", "end"] = "task"


class EdgeView(BaseModel):
    source: str
    target: str
    label: str | None = None
    taken: bool = False


class EndView(BaseModel):
    """How a finished run ended, for the End marker: who decided and why."""

    verdict: Literal["approved", "rejected", "closed"]
    label: str  # short, for the arrow: "Accepted by Maya Chen", "Rejected by Alex"
    title: str  # fuller, for the End box: "Rejected by Alex at Quote approval"
    by: str | None = None
    reason: str | None = None
    at: datetime | None = None


class RfpProgressResponse(BaseModel):
    rfp_ref: str
    current_stage: str | None
    current_node: str | None
    finished: bool
    outcome: str | None  # accepted | rejected | blocked | closed | None
    stages: list[StageView]
    nodes: list[NodeView]
    edges: list[EdgeView]
    end: EndView | None = None  # set once the run has finished
