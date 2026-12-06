"""Every LLM call goes through here (design §7.2, D2).

Pattern: load a prompt template -> call Claude through LlamaIndex's Anthropic LLM with a native
structured-output schema built from a Pydantic class in models/llm -> validate -> retry once with the
validation error -> compare confidence to the threshold -> record model, params, prompt version,
output, and token usage in agent_step and Langfuse.
"""

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Generic, TypeVar

import anthropic
from llama_index.core.llms import LLM, ChatMessage, MessageRole
from pydantic import BaseModel, ValidationError

from ai_workflows.observability.langfuse_client import emit_generation
from ai_workflows.observability.steps import record_step
from models.config.settings import get_settings
from models.domain.enums import Actor, StepStatus
from models.llm.base import LlmDecision

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
PROMPT_DIR = Path(__file__).parent / "prompts"


# ---------- prompts ----------


@dataclass(frozen=True)
class PromptTemplate:
    name: str
    version: str
    system: str
    user: str

    def render(self, **variables: Any) -> tuple[str, str]:
        """Fill {{name}} placeholders in both sections (a system-section variable was once left unfilled)."""
        system, user = self.system, self.user
        for k, v in variables.items():
            text = v if isinstance(v, str) else json.dumps(v, indent=2, default=str)
            system = system.replace("{{" + k + "}}", text)
            user = user.replace("{{" + k + "}}", text)
        return system, user


@lru_cache
def load_prompt(name: str) -> PromptTemplate:
    """Template files: '# version: vN', then '## system' and '## user' sections. Variables are {{name}}."""
    text = (PROMPT_DIR / f"{name}.txt").read_text()
    header, _, rest = text.partition("\n")
    version = header.split(":", 1)[1].strip() if header.startswith("# version:") else "v0"
    system, _, user = rest.partition("## user")
    system = system.replace("## system", "", 1).strip()
    return PromptTemplate(name, version, system, user.strip())


# ---------- LLM factory (overridable in tests) ----------


def _default_llm() -> LLM:
    from llama_index.llms.anthropic import Anthropic

    s = get_settings()
    return Anthropic(
        model=s.llm_model,
        api_key=s.anthropic_api_key or None,
        temperature=s.llm_temperature,
        max_tokens=s.llm_max_tokens,
        max_retries=3,
        timeout=120,
    )


_llm_factory: Callable[[], LLM] = _default_llm


def set_llm_factory(factory: Callable[[], LLM] | None) -> None:
    global _llm_factory
    _llm_factory = factory or _default_llm


def sent_params(llm: LLM) -> dict[str, Any]:
    """Parameters actually sent; LlamaIndex drops temperature for models that reject it."""
    s = get_settings()
    params: dict[str, Any] = {
        "max_tokens": s.llm_max_tokens,
        "effort": s.llm_effort,
        "max_validation_retries": s.llm_max_retries,
    }
    model_kwargs = getattr(llm, "_model_kwargs", {})
    if "temperature" in model_kwargs:
        params["temperature"] = model_kwargs["temperature"]
    return params


# ---------- the call ----------


def decisions_in(output: BaseModel) -> list[LlmDecision]:
    """An LlmDecision, or a batch whose list field holds LlmDecision items."""
    if isinstance(output, LlmDecision):
        return [output]
    for value in output.__dict__.values():
        if isinstance(value, list) and value and all(isinstance(v, LlmDecision) for v in value):
            return value
    return []


def summarize(output: BaseModel) -> tuple[float | None, str, list[dict]]:
    """(confidence, reasoning, evidence) for one decision or a batch (lowest confidence wins)."""
    items = decisions_in(output)
    if not items:
        return None, "Model returned an empty batch.", []
    if len(items) == 1 and items[0] is output:
        return output.confidence, output.reasoning, [e.model_dump() for e in output.evidence]
    conf = min(i.confidence for i in items)
    reasoning = (
        f"Batch of {len(items)}; lowest confidence {conf:.2f}. "
        + " | ".join(i.reasoning for i in items[:5])
        + (" …" if len(items) > 5 else "")
    )
    return conf, reasoning, [e.model_dump() for i in items for e in i.evidence]


@dataclass
class LlmResult(Generic[T]):
    output: T | None
    accepted: bool  # output exists and confidence meets the threshold (or no threshold applies)
    error: str | None
    model: str
    params: dict[str, Any]
    prompt_version: str
    threshold: float | None
    attempts: int = 0
    usage: dict[str, int] = field(default_factory=dict)

    @property
    def needs_human(self) -> bool:
        return not self.accepted


def structured_call(
    prompt_name: str,
    output_cls: type[T],
    variables: dict[str, Any],
    *,
    node: str,
    action: str,
    source_ref: str,
    threshold: float | None = None,
    thread_ref: str | None = None,
    lane_ref: str | None = None,
    email_message_id: int | None = None,
    import_job_id: int | None = None,
    record: bool = True,
) -> LlmResult[T]:
    s = get_settings()
    prompt = load_prompt(prompt_name)
    system, user = prompt.render(**variables)
    llm = _llm_factory()
    params = sent_params(llm)
    schema = {"type": "json_schema", "schema": anthropic.transform_schema(output_cls)}
    output_config = {"format": schema, "effort": s.llm_effort}

    attempts = 0
    usage: dict[str, int] = {}
    error: str | None = None
    output: T | None = None
    user_text = user
    started = time.time()
    while attempts <= s.llm_max_retries:
        attempts += 1
        try:
            resp = llm.chat(
                [
                    ChatMessage(role=MessageRole.SYSTEM, content=system),
                    ChatMessage(role=MessageRole.USER, content=user_text),
                ],
                output_config=output_config,
            )
        except Exception as e:  # API errors are already retried with backoff by the SDK client
            error = f"{type(e).__name__}: {e}"
            break
        raw = resp.raw or {}
        u = raw.get("usage")
        if u is not None:
            for k in ("input_tokens", "output_tokens"):
                usage[k] = usage.get(k, 0) + int(getattr(u, k, 0) or 0)
        stop = raw.get("stop_reason")
        if stop == "refusal":
            error = "The model declined this request (stop_reason=refusal)."
            break
        text = resp.message.content or ""
        try:
            output = output_cls.model_validate_json(text)
            error = None
            break
        except ValidationError as e:
            error = f"Output failed validation: {e.errors(include_url=False)}"
            user_text = (
                f"{user}\n\nYour previous answer did not validate against the required schema.\n"
                f"Error: {error}\nPrevious answer: {text[:4000]}\nReturn a corrected answer."
            )
            if stop == "max_tokens":
                error = "Output was cut off at max_tokens."

    conf, why, evidence = summarize(output) if output is not None else (None, "", [])
    accepted = output is not None and (threshold is None or (conf is not None and conf >= threshold))
    result = LlmResult(
        output=output,
        accepted=accepted,
        error=error,
        model=s.llm_model,
        params=params,
        prompt_version=f"{prompt.name}@{prompt.version}",
        threshold=threshold,
        attempts=attempts,
        usage=usage,
    )

    emit_generation(
        f"{node}.{action}",
        model=s.llm_model,
        model_parameters=params,
        input={"system": system, "user": user},
        output=output.model_dump(mode="json") if output else error,
        usage={"input": usage.get("input_tokens", 0), "output": usage.get("output_tokens", 0)} if usage else None,
        metadata={
            "prompt_version": result.prompt_version,
            "attempts": attempts,
            "latency_s": round(time.time() - started, 2),
            "threshold": threshold,
            "accepted": accepted,
        },
    )
    if record:
        if output is None:
            reasoning = f"LLM call failed after {attempts} attempt(s); sent to a human. {error}"
        elif accepted:
            reasoning = why
        else:
            reasoning = (
                f"Confidence {conf:.2f} is below the threshold {threshold:.2f}; "
                f"not used automatically. Model reasoning: {why}"
            )
        record_step(
            node,
            action,
            actor=Actor.AGENT,
            status=StepStatus.DONE if output is not None else StepStatus.ERROR,
            source_ref=source_ref,
            reasoning=reasoning,
            thread_ref=thread_ref,
            lane_ref=lane_ref,
            email_message_id=email_message_id,
            import_job_id=import_job_id,
            evidence=evidence,
            confidence=conf,
            threshold=threshold,
            model=s.llm_model,
            model_params={**params, "usage": usage, "attempts": attempts},
            prompt_version=result.prompt_version,
            output=output.model_dump(mode="json") if output else {"error": error},
        )
    return result
