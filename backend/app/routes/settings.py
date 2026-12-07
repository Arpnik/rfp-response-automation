"""GET/PUT /settings/route-priority (design §3, §14). Max legs is stored next to it (user decision).

GET /settings/transit-tables and POST /settings/transit-tables/{import_id}: the uploaded transit-table
files and invalidating / re-validating one (design §7.5).
"""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Integer, cast
from sqlmodel import Session, col, func, select

from ai_workflows.integrations.email.config import EmailConfigError, mail_server
from ai_workflows.observability.langfuse_client import trace_log_path, tracing_error, tracing_mode
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.repo import aware, get_setting, routing_settings, set_setting
from ai_workflows.tools.routing.transit import current_graph, set_transit_table_valid
from backend.app.persistence.session import get_session
from backend.app.services.checkpoints import resume_transit_waiters
from models.api.request.route_priority import RoutePrioritySettingRequest
from models.api.request.transit_table_action import TransitTableActionRequest
from models.api.response.route_priority import PriorityOption, RoutePrioritySettingResponse
from models.api.response.transit_table import TransitTableResponse, TransitTablesResponse
from models.config.settings import REPO_ROOT, get_settings
from models.config.user_settings import (
    AUTO_APPROVE_ROUTE_PLAN_KEY,
    MAX_LEGS_KEY,
    ROUTE_PRIORITY_KEY,
    ROUTE_PRIORITY_LABELS,
)
from models.db.tables import AgentStepRow, Flight, ImportJob, UserSetting
from models.domain.enums import Actor, RoutePriority

router = APIRouter(prefix="/settings", tags=["settings"])


def _view(s: Session) -> RoutePrioritySettingResponse:
    current = routing_settings(s)
    last = get_setting(s, ROUTE_PRIORITY_KEY)
    history = s.exec(
        select(UserSetting)
        .where(col(UserSetting.key).in_([ROUTE_PRIORITY_KEY, MAX_LEGS_KEY, AUTO_APPROVE_ROUTE_PLAN_KEY]))
        .order_by(col(UserSetting.id).desc())
        .limit(20)
    ).all()
    return RoutePrioritySettingResponse(
        priority=current.priority,
        max_legs=current.max_legs,
        auto_approve_route_plan=current.auto_approve_route_plan,
        options=[
            PriorityOption(value=p.value, label=ROUTE_PRIORITY_LABELS[p], enabled=p != RoutePriority.LOWEST_COST)
            for p in RoutePriority
        ],
        changed_by=last.changed_by if last else None,
        changed_at=aware(last.changed_at) if last else None,
        history=[
            {"key": h.key, "value": h.value, "changed_by": h.changed_by, "changed_at": aware(h.changed_at)}
            for h in history
        ],
    )


@router.get("/route-priority", response_model=RoutePrioritySettingResponse)
def get_route_priority(s: Session = Depends(get_session)) -> RoutePrioritySettingResponse:
    return _view(s)


@router.put("/route-priority", response_model=RoutePrioritySettingResponse)
def put_route_priority(
    req: RoutePrioritySettingRequest, s: Session = Depends(get_session)
) -> RoutePrioritySettingResponse:
    if req.priority == RoutePriority.LOWEST_COST:
        raise HTTPException(422, "Lowest cost is disabled until cost data is imported (A5).")
    current = routing_settings(s)
    if req.priority != current.priority:
        set_setting(s, ROUTE_PRIORITY_KEY, req.priority.value, req.changed_by)
    if req.max_legs != current.max_legs:
        set_setting(s, MAX_LEGS_KEY, str(req.max_legs), req.changed_by)
    auto = current.auto_approve_route_plan if req.auto_approve_route_plan is None else req.auto_approve_route_plan
    if auto != current.auto_approve_route_plan:
        set_setting(s, AUTO_APPROVE_ROUTE_PLAN_KEY, "true" if auto else "false", req.changed_by)
    s.commit()
    record_step(
        "settings",
        "route_priority",
        actor=Actor.HUMAN,
        source_ref=f"human:{req.changed_by}",
        thread_ref="inbox",
        reasoning=f"{req.changed_by} set route priority to '{req.priority.value}', max "
        f"legs to {req.max_legs}, and auto mode {'on' if auto else 'off'}. Applies to the next route planning.",
    )
    return _view(s)


TABLE_ACTIONS = ("transit_table_invalidated", "transit_table_validated")


def _transit_tables(s: Session) -> TransitTablesResponse:
    graph = current_graph()
    # Postgres has no max(boolean), so count a file as valid when any of its flights is active (max of 0/1).
    counts = s.exec(
        select(Flight.import_job_id, func.count(col(Flight.id)), func.max(cast(col(Flight.active), Integer))).group_by(
            col(Flight.import_job_id)
        )
    ).all()
    ids = [jid for jid, _, _ in counts if jid is not None]
    jobs = {j.id: j for j in s.exec(select(ImportJob).where(col(ImportJob.id).in_(ids))).all()}
    last: dict[int, AgentStepRow] = {}
    for step in s.exec(
        select(AgentStepRow)
        .where(col(AgentStepRow.import_job_id).in_(ids), col(AgentStepRow.action).in_(TABLE_ACTIONS))
        .order_by(col(AgentStepRow.id))
    ).all():
        last[step.import_job_id or 0] = step
    tables = []
    for jid, n, active in counts:
        job = jobs.get(jid) if jid is not None else None
        if job is None:
            continue
        change = last.get(job.id)
        tables.append(
            TransitTableResponse(
                import_job_id=job.id,
                file_name=job.file_name,
                sheet_name=job.sheet_name,
                uploaded_at=aware(job.created_at),
                source_ref=job.source_ref,
                flights=n,
                valid=bool(active),
                flights_in_use=graph.in_use.get(job.id, 0),
                last_changed_by=change.source_ref.removeprefix("human:") if change else None,
                last_changed_at=aware(change.created_at) if change else None,
            )
        )
    tables.sort(key=lambda t: t.import_job_id, reverse=True)
    return TransitTablesResponse(tables=tables, flights_in_graph=graph.flight_count, valid_tables=len(graph.tables))


@router.get("/transit-tables", response_model=TransitTablesResponse)
def get_transit_tables(s: Session = Depends(get_session)) -> TransitTablesResponse:
    return _transit_tables(s)


@router.post("/transit-tables/{import_id}", response_model=TransitTablesResponse)
def set_transit_table(
    import_id: int, req: TransitTableActionRequest, s: Session = Depends(get_session)
) -> TransitTablesResponse:
    """Invalidate or re-validate a whole uploaded file. Routes already chosen are not changed."""
    try:
        set_transit_table_valid(import_id, req.valid, req.changed_by)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    if req.valid:
        resume_transit_waiters(import_id)  # RFPs paused for lack of a transit table can continue
    s.expire_all()
    return _transit_tables(s)


config_router = APIRouter(tags=["config"])


def _repo_relative(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def _provider_label() -> str | None:
    address = get_settings().app_email
    if not address:
        return None
    try:
        srv = mail_server(address)
        return f"{srv.name} ({srv.imap_host})"
    except EmailConfigError as e:
        return f"misconfigured: {e}"


@config_router.get("/config")
def config(s: Session = Depends(get_session)) -> dict:
    st = get_settings()
    return {
        "threshold": st.triage_min_confidence,
        "model": st.llm_model,
        "effort": st.llm_effort,
        "app_email": st.app_email or None,
        "pricing_email": st.pricing_email or None,
        "email_configured": bool(st.app_email and st.app_email_password),
        "max_file_mb": st.max_file_mb,
        "email_provider": _provider_label(),
        "llm_configured": bool(st.anthropic_api_key),
        "langfuse_host": st.langfuse_host if st.langfuse_enabled else None,
        "langfuse_trace_url": (
            f"{st.langfuse_host.rstrip('/')}/project/{st.langfuse_project_id}/traces/{{trace_id}}"
            if st.langfuse_enabled and st.langfuse_project_id
            else None
        ),
        "tracing": tracing_mode(),
        "tracing_error": tracing_error(),
        "trace_log": None if tracing_mode() == "langfuse" else _repo_relative(trace_log_path()),
        "dev_email_injection": st.dev_email_injection,
        "flights_loaded": current_graph().flight_count,
        "poll_seconds": st.email_poll_seconds,
    }
