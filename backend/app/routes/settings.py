"""GET/PUT /settings/route-priority (design §3, §14). Max legs is stored next to it (user decision)."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, col, select

from ai_workflows.integrations.email.config import EmailConfigError, mail_server
from ai_workflows.observability.langfuse_client import trace_log_path, tracing_error, tracing_mode
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.repo import aware, get_setting, routing_settings, set_setting
from backend.app.persistence.session import get_session
from models.api.request.route_priority import RoutePrioritySettingRequest
from models.api.response.route_priority import PriorityOption, RoutePrioritySettingResponse
from models.config.settings import REPO_ROOT, get_settings
from models.config.user_settings import MAX_LEGS_KEY, ROUTE_PRIORITY_KEY, ROUTE_PRIORITY_LABELS
from models.db.tables import Flight, UserSetting
from models.domain.enums import Actor, RoutePriority

router = APIRouter(prefix="/settings", tags=["settings"])


def _view(s: Session) -> RoutePrioritySettingResponse:
    current = routing_settings(s)
    last = get_setting(s, ROUTE_PRIORITY_KEY)
    history = s.exec(
        select(UserSetting)
        .where(col(UserSetting.key).in_([ROUTE_PRIORITY_KEY, MAX_LEGS_KEY]))
        .order_by(col(UserSetting.id).desc())
        .limit(20)
    ).all()
    return RoutePrioritySettingResponse(
        priority=current.priority,
        max_legs=current.max_legs,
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
    s.commit()
    record_step(
        "settings",
        "route_priority",
        actor=Actor.HUMAN,
        source_ref=f"human:{req.changed_by}",
        thread_ref="inbox",
        reasoning=f"{req.changed_by} set route priority to '{req.priority.value}' and max "
        f"legs to {req.max_legs}. Applies to the next route planning.",
    )
    return _view(s)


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
        "flights_loaded": len(s.exec(select(Flight.id).where(Flight.active == True)).all()),
        "poll_seconds": st.email_poll_seconds,
    }
