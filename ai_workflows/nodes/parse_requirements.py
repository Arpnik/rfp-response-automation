"""parse_requirements: the LLM parses every lane (batches of ~20) into services + free-text notes.

Keyword rules run as a cross-check (user decision, updating D1). A lane goes to the requirement
confirmation checkpoint when the LLM is unsure, flags an ambiguous phrase, fails, or disagrees with
the keyword rules. Nothing is guessed.
"""

from ai_workflows.llm.client import structured_call
from ai_workflows.nodes._common import resuming, wait_for_human
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import lanes_for, one, routing_settings
from ai_workflows.tools.requirements.keywords import apply_keyword_rules
from models.config.settings import get_settings
from models.db.tables import Lane, Rfp
from models.domain.enums import Actor, CheckpointType, Service
from models.llm.outputs import RequirementExtractionBatch
from models.workflow.state import RfpWorkflowState

BATCH_SIZE = 20


def parse_requirements(state: RfpWorkflowState) -> dict:
    payload = resuming(state, CheckpointType.REQUIREMENT_CONFIRMATION)
    if payload is None:
        flagged = _parse_all(state)
        if not flagged:
            return {"branch": "next"}
        payload = {"lanes": flagged}
    decision = wait_for_human(
        state,
        CheckpointType.REQUIREMENT_CONFIRMATION,
        payload,
        node="parse_requirements",
        reasoning=f"{len(payload['lanes'])} lane(s) need their services confirmed.",
    )
    reviewer = decision.get("_decided_by") or "reviewer"
    confirmed: dict[str, list[str]] = decision.get("lanes", {})
    with session_scope() as s:
        for item in payload["lanes"]:
            lane = one(s, Lane, item["lane_id"])
            services = confirmed.get(str(lane.id), item["proposed_services"])
            lane.parsed_requirements = [Service(x).value for x in services]
            lane.requirements_method = "human"
            lane.ambiguous_phrases = []
    record_step(
        "parse_requirements",
        "human_confirmation",
        actor=Actor.HUMAN,
        source_ref=f"human:{reviewer}",
        thread_ref=state.rfp_ref,
        reasoning=decision.get("notes") or f"{reviewer} confirmed services for {len(payload['lanes'])} lane(s).",
        output={"lanes": confirmed},
    )
    return {"branch": "next"}


def _parse_all(state: RfpWorkflowState) -> list[dict]:
    threshold = get_settings().triage_min_confidence
    with session_scope() as s:
        lanes = [
            (ln.id, ln.lane_ref, ln.origin, ln.destination, ln.raw_requirements_text)
            for ln in lanes_for(s, state.rfp_id)
        ]
        request = (one(s, Rfp, state.rfp_id).raw_text or "").strip()
        auto = routing_settings(s).auto_approve_route_plan
    flagged: list[dict] = []
    for start in range(0, len(lanes), BATCH_SIZE):
        batch = lanes[start : start + BATCH_SIZE]
        refs = [b[1] for b in batch]
        # No per-lane column: every lane carries the same request text (email body + attached files). Send it
        # once, not once per lane, so a long attached document isn't repeated 20 times.
        notes = {t for *_, t in batch}
        shared = notes.pop() if len(notes) == 1 and len(batch) > 1 else None
        # A lane with a blank note (an empty cell, or nothing read for it) is read from the whole request.
        if shared is None and request and any(not (t or "").strip() for *_, t in batch):
            shared = request
        res = structured_call(
            "requirement_extraction",
            RequirementExtractionBatch,
            {
                "shared_request": shared or "(none: each lane has its own note)",
                "lanes": [
                    {
                        "lane_reference": r,
                        "origin": o,
                        "destination": d,
                        "note": None if shared and (shared == t or not (t or "").strip()) else t,
                    }
                    for _, r, o, d, t in batch
                ],
            },
            node="parse_requirements",
            action=f"llm_batch_{start // BATCH_SIZE + 1}",
            source_ref=f"lanes:{refs[0]}..{refs[-1]}",
            thread_ref=state.rfp_ref,
        )
        by_ref = {x.lane_reference.upper(): x for x in (res.output.lanes if res.output else [])}
        for lane_id, ref, _o, _d, text in batch:
            kw = apply_keyword_rules(text if (text or "").strip() else (shared or ""), ref)
            out = by_ref.get(ref.upper())
            problems: list[str] = []
            if out is None:
                problems.append("The LLM returned no result for this lane." + (f" {res.error}" if res.error else ""))
            else:
                if out.confidence < threshold:
                    problems.append(f"LLM confidence {out.confidence:.2f} is below {threshold:.2f}.")
                if out.ambiguous_phrases:
                    problems.append("Ambiguous: " + "; ".join(out.ambiguous_phrases))
                if kw.decided and set(kw.services) != set(out.required_services):
                    problems.append(
                        f"Keyword rules found {sorted(s.value for s in kw.services)}, the LLM found "
                        f"{sorted(s.value for s in out.required_services)}."
                    )
            services = [sv.value for sv in (out.required_services if out else kw.services)]
            # Every service Claude or the keyword rules found (a note can ask for several): pre-ticked for a
            # reviewer, or used as is in auto mode. Standard cargo is dropped next to a special service.
            sources: dict[str, list[str]] = {}
            for sv in services:
                sources.setdefault(sv, []).append("Claude")
            for sv in out.possible_services if out else []:
                sources.setdefault(sv.value, []).append("Claude (unsure)")
            for sv in kw.candidates:
                sources.setdefault(sv.value, []).append("keyword rules")
            if len(sources) > 1:
                sources.pop(Service.STANDARD_GENERAL_CARGO.value, None)
            auto_note = ""
            if problems and auto and out is not None and out.confidence >= threshold:
                # Auto mode: Claude is confident, so take every service found (required and possible) without
                # waiting for a person. The reasons it would have been reviewed are kept in the step.
                services = list(sources)
                auto_note = (
                    f" Auto mode: used every service found ({', '.join(services) or 'none'}) without review; "
                    + (" ".join(problems))
                )
                problems = []
            with session_scope() as s:
                lane = one(s, Lane, lane_id)
                lane.parsed_requirements = services
                lane.requirements_notes = out.notes if out else None
                lane.requirements_confidence = out.confidence if out else None
                lane.ambiguous_phrases = out.ambiguous_phrases if out else []
                lane.keyword_services = [sv.value for sv in kw.services] if kw.decided else None
                lane.requirements_method = ("llm_auto" if auto_note else "llm") if out else "keyword"
            record_step(
                "parse_requirements",
                "lane_requirements",
                source_ref=f"lane:{ref}#requirements_text",
                thread_ref=state.rfp_ref,
                lane_ref=ref,
                reasoning=(
                    f"{out.reasoning} Keyword cross-check: "
                    + ("agrees." if kw.decided and not problems else kw.reasoning)
                    + auto_note
                    if out
                    else f"The LLM gave no answer for this lane, so a person must confirm. {kw.reasoning}"
                ),
                evidence=[e.model_dump() for e in out.evidence] if out else kw.evidence,
                confidence=out.confidence if out else None,
                threshold=threshold,
                output={
                    "services": services,
                    "possible_services": [sv.value for sv in out.possible_services] if out else [],
                    "notes": out.notes if out else None,
                    "keyword_services": [sv.value for sv in kw.services] if kw.decided else None,
                    "needs_confirmation": bool(problems),
                    "problems": problems,
                },
            )
            if problems:
                flagged.append(
                    {
                        "lane_id": lane_id,
                        "lane_ref": ref,
                        "text": text,
                        "proposed_services": list(sources),
                        "sources": sources,
                        "notes": out.notes if out else None,
                        "problems": problems,
                    }
                )
    return flagged
