"""File import with column mapping (design §6). Used for uploads, email attachments, and pricing tables."""

from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from ai_workflows.llm.client import structured_call
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import one
from ai_workflows.tools.imports.documents import CUT_MARK, MAX_EMAIL_CHARS
from ai_workflows.tools.imports.filenames import safe_file_name
from ai_workflows.tools.imports.mapping import mapping_problems, match_headers
from ai_workflows.tools.imports.reader import file_hash, list_sheets, read_sheet
from ai_workflows.tools.imports.validate import validate_rows
from ai_workflows.tools.routing.transit import add_transit_table
from models.config.settings import get_settings
from models.db.tables import Flight, ImportJob
from models.domain.enums import Actor, ImportDataset, ImportSource, ImportStatus, MappingMethod, StepStatus
from models.imports.rows import CANONICAL_FIELDS, FIELD_DESCRIPTIONS
from models.llm.outputs import ColumnMappingBatch, LaneTextExtraction


def store_file(content: bytes, file_name: str, subdir: str = "imports") -> tuple[str, str]:
    h = file_hash(content)
    folder = get_settings().storage_dir / subdir
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{h[:16]}_{safe_file_name(file_name)}"
    if not path.exists():
        path.write_bytes(content)
    return str(path), h


def _src(job: ImportJob, col: str | None = None) -> str:
    return (
        f"file:{job.file_name}"
        + (f"#sheet={job.sheet_name}" if job.sheet_name else "")
        + (f"#col={col}" if col else "")
    )


def create_import(
    content: bytes,
    file_name: str,
    dataset: ImportDataset,
    source: ImportSource,
    *,
    source_ref: str | None = None,
    sheet: str | None = None,
    thread_ref: str | None = None,
    email_message_id: int | None = None,
) -> ImportJob:
    threshold = get_settings().triage_min_confidence
    path, h = store_file(content, file_name)
    sheets = list_sheets(content, file_name)
    with session_scope() as s:
        job = ImportJob(
            dataset=dataset,
            source=source,
            source_ref=source_ref,
            file_name=file_name,
            file_hash=h,
            stored_path=path,
            sheet_name=sheet,
            available_sheets=sheets,
            threshold_used=threshold,
            status=ImportStatus.NEEDS_SHEET,
        )
        s.add(job)
        s.flush()
        job_id = job.id
    record_step(
        "ingest",
        "store_file",
        source_ref=f"file:{file_name}",
        thread_ref=thread_ref,
        import_job_id=job_id,
        email_message_id=email_message_id,
        reasoning=f"Stored the original file unchanged (sha256 {h[:12]}…); {len(sheets) or 'no'} sheet(s).",
        output={"sheets": sheets, "dataset": dataset},
    )
    if len(sheets) > 1 and sheet is None:
        record_step(
            "ingest",
            "choose_sheet",
            source_ref=f"file:{file_name}",
            thread_ref=thread_ref,
            import_job_id=job_id,
            status=StepStatus.WAITING_FOR_HUMAN,
            reasoning=f"The workbook has {len(sheets)} sheets ({', '.join(sheets)}); a user must pick one (A17).",
        )
        return get_job(job_id)
    return map_sheet(job_id, sheet or (sheets[0] if sheets else None), thread_ref=thread_ref)


def get_job(job_id: int) -> ImportJob:
    with session_scope() as s:
        return one(s, ImportJob, job_id)


def map_sheet(job_id: int, sheet: str | None, *, thread_ref: str | None = None) -> ImportJob:
    with session_scope() as s:
        job = one(s, ImportJob, job_id)
        content = Path(job.stored_path).read_bytes()
        data = read_sheet(content, job.file_name, sheet)
        job.sheet_name = sheet
        job.headers = data.headers
        job.sample_rows = [list(map(_jsonable, r)) for r in data.rows[:5]]
        job.row_count = len(data.rows)
        dataset = ImportDataset(job.dataset)
        m = match_headers(data.headers, dataset)
        mapping, methods, conf, why = dict(m.mapping), dict(m.methods), dict(m.confidence), dict(m.reasoning)
        threshold = job.threshold_used
        s.flush()
        snapshot = (job.file_name, job.sheet_name)
    for header, fld in m.mapping.items():
        record_step(
            "column_mapper",
            f"map:{methods[header]}",
            source_ref=_src(job, header),
            thread_ref=thread_ref,
            import_job_id=job_id,
            reasoning=why[header],
            confidence=1.0,
            threshold=threshold,
            output={"header": header, "field": fld},
        )

    if m.unmatched:
        taken = sorted(f for f in mapping.values() if f)
        cols = []
        for h in m.unmatched:
            i = data.headers.index(h)
            cols.append({"header": h, "samples": [str(r[i]) for r in data.rows[:5] if i < len(r) and r[i] is not None]})
        fields = "\n".join(f"- {f}: {FIELD_DESCRIPTIONS[f]}" for f in CANONICAL_FIELDS[dataset])
        res = structured_call(
            "column_mapping",
            ColumnMappingBatch,
            {
                "file_name": snapshot[0],
                "dataset": dataset.value,
                "fields": fields,
                "taken": ", ".join(taken) or "none",
                "columns": cols,
            },
            node="column_mapper",
            action="llm_map_columns",
            source_ref=_src(job),
            thread_ref=thread_ref,
            import_job_id=job_id,
        )
        by_header = {cm.source_header: cm for cm in (res.output.mappings if res.output else [])}
        for h in m.unmatched:
            cm = by_header.get(h)
            fld = cm.canonical_field if cm and cm.canonical_field in CANONICAL_FIELDS[dataset] else None
            mapping[h] = fld
            methods[h] = MappingMethod.LLM.value
            conf[h] = cm.confidence if cm else 0.0
            why[h] = cm.reasoning if cm else f"LLM gave no mapping. {res.error or ''}".strip()

    problems = mapping_problems(mapping, conf, threshold, dataset)
    # A header the LLM confidently mapped to nothing is fine; only mapped fields need confidence.
    status = ImportStatus.NEEDS_MAPPING_REVIEW if problems else ImportStatus.MAPPED
    with session_scope() as s:
        job = one(s, ImportJob, job_id)
        job.mapping, job.mapping_methods, job.mapping_confidence, job.mapping_reasoning = mapping, methods, conf, why
        job.status = status
        if status == ImportStatus.MAPPED:
            _validate_into(job, data.headers, data.rows)
    if problems:
        record_step(
            "column_mapper",
            "mapping_review_needed",
            source_ref=_src(job),
            thread_ref=thread_ref,
            import_job_id=job_id,
            status=StepStatus.WAITING_FOR_HUMAN,
            threshold=threshold,
            reasoning="Mapping is not confident enough to use automatically: " + " ".join(problems),
            output={"mapping": mapping, "problems": problems},
        )
    else:
        _record_validation(job_id, thread_ref)
    return get_job(job_id)


def _jsonable(v: Any) -> Any:
    return v if isinstance(v, (str, int, float, bool)) or v is None else str(v)


def _validate_into(job: ImportJob, headers: list[str], rows: list[list[Any]]) -> None:
    valid, issues = validate_rows(headers, rows, job.mapping, ImportDataset(job.dataset))
    job.rows = valid
    job.valid_row_count = len(valid)
    job.validation_errors = [i.model_dump() for i in issues]


def _record_validation(job_id: int, thread_ref: str | None) -> None:
    job = get_job(job_id)
    record_step(
        "ingest",
        "validate_rows",
        source_ref=_src(job),
        thread_ref=thread_ref,
        import_job_id=job_id,
        status=StepStatus.DONE,
        reasoning=f"{job.valid_row_count} of {job.row_count} rows valid; "
        f"{len(job.validation_errors)} problem(s) shown to the user, not dropped silently.",
        output={"errors": job.validation_errors[:20]},
    )


def apply_mapping_decision(
    job_id: int,
    mapping: dict[str, str | None] | None,
    reviewer: str,
    *,
    reject: bool = False,
    thread_ref: str | None = None,
) -> ImportJob:
    """Human confirms or corrects the mapping (column_mapping_review), or rejects the file."""
    with session_scope() as s:
        job = one(s, ImportJob, job_id)
        if reject:
            job.status = ImportStatus.REJECTED
        else:
            final = dict(job.mapping)
            for h, f in (mapping or {}).items():
                if final.get(h) != f:
                    final[h] = f
                    job.mapping_methods = {**job.mapping_methods, h: MappingMethod.HUMAN.value}
                    job.mapping_confidence = {**job.mapping_confidence, h: 1.0}
                    job.mapping_reasoning = {**job.mapping_reasoning, h: f"Set by {reviewer}."}
            # Every mapped column is now confirmed by the human.
            job.mapping_confidence = {h: 1.0 for h in final}
            job.mapping = final
            data = read_sheet(Path(job.stored_path).read_bytes(), job.file_name, job.sheet_name)
            problems = mapping_problems(final, job.mapping_confidence, job.threshold_used, ImportDataset(job.dataset))
            if problems:
                raise ValueError("; ".join(problems))
            _validate_into(job, data.headers, data.rows)
            job.status = ImportStatus.MAPPED
    record_step(
        "column_mapper",
        "human_mapping_decision",
        actor=Actor.HUMAN,
        thread_ref=thread_ref,
        source_ref=f"human:{reviewer}",
        import_job_id=job_id,
        reasoning="Rejected the file." if reject else f"{reviewer} confirmed the column mapping.",
        output={"mapping": mapping, "reject": reject},
    )
    if not reject:
        _record_validation(job_id, thread_ref)
    return get_job(job_id)


LANE_FIELDS = CANONICAL_FIELDS[ImportDataset.RFP_LANES]


def create_text_import(
    content: bytes,
    file_name: str,
    text: str,
    source: ImportSource,
    *,
    source_ref: str | None = None,
    thread_ref: str | None = None,
    email_message_id: int | None = None,
) -> ImportJob:
    """RFP lanes read by Claude from a whole email (body and every attachment) or an uploaded written request,
    whatever its mix of prose and tables. Claude's lanes are used straight away when it is confident (at least
    the threshold) and every lane is complete and valid, with or without auto mode (user decision). Otherwise,
    or when Claude can't read the text, or the text was cut off for length, a person confirms or corrects them
    next to the text before the RFP goes on."""
    threshold = get_settings().triage_min_confidence
    path, h = store_file(content, file_name)
    text = text.strip()[: MAX_EMAIL_CHARS + 200]  # read_email already cut it, with a visible mark
    res = None
    if text:
        res = structured_call(
            "lane_extraction",
            LaneTextExtraction,
            {"file_name": file_name, "text": text},
            node="column_mapper",
            action="llm_extract_lanes",
            source_ref=f"file:{file_name}",
            thread_ref=thread_ref,
            email_message_id=email_message_id,
        )
    out = res.output if res else None
    grid = [[getattr(ln, f) for f in LANE_FIELDS] for ln in out.lanes] if out else []
    cannot = out is None or out.cannot_parse or not grid
    if not text:
        reason = "No text could be read from this file (it may be a scanned image)."
    elif out is None:
        reason = f"Claude could not read the text: {res.error if res else 'no answer'}"
    elif cannot:
        reason = out.cannot_parse_reason or "Claude found no lanes in this text."
    else:
        reason = out.reasoning
    confidence = out.confidence if out else 0.0
    cut = CUT_MARK in text  # lanes may be missing: a person checks
    with session_scope() as s:
        job = ImportJob(
            dataset=ImportDataset.RFP_LANES,
            source=source,
            source_ref=source_ref,
            file_name=file_name,
            file_hash=h,
            stored_path=path,
            threshold_used=threshold,
            status=ImportStatus.NEEDS_MAPPING_REVIEW,
            headers=LANE_FIELDS,
            sample_rows=[list(map(_jsonable, r)) for r in grid],
            row_count=len(grid),
            mapping={f: f for f in LANE_FIELDS},
            mapping_methods={f: MappingMethod.LLM.value for f in LANE_FIELDS},
            mapping_confidence={f: confidence for f in LANE_FIELDS},
            mapping_reasoning={f: reason for f in LANE_FIELDS},
            source_text=text,
        )
        _validate_into(job, LANE_FIELDS, grid)
        accepted = not cannot and not cut and not job.validation_errors and confidence >= threshold
        if accepted:
            job.status = ImportStatus.MAPPED
        job.extraction = {
            "cannot_parse": cannot,
            "reason": reason,
            "confidence": confidence,
            "auto_accepted": accepted,
        }
        s.add(job)
        s.flush()
        job_id = job.id
        problems = len(job.validation_errors)
    if accepted:
        why = (
            f"Claude read {len(grid)} lane(s) with confidence {confidence:.2f} (≥ {threshold}), all complete and "
            "valid; used as is."
        )
    elif cannot:
        why = f"Claude could not read the lanes: {reason} A person enters them, next to the text."
    else:
        why = (
            f"Claude read {len(grid)} lane(s) with confidence {confidence:.2f}"
            + (f"; {problems} value(s) missing or invalid" if problems else "")
            + (f", below {threshold}" if confidence < threshold else "")
            + ("; the email was too long and was cut off, so lanes may be missing" if cut else "")
            + ". A person confirms or corrects them, next to the text."
        )
    record_step(
        "column_mapper",
        "lanes_from_text" if accepted else "lanes_from_text_review",
        source_ref=f"file:{file_name}",
        thread_ref=thread_ref,
        import_job_id=job_id,
        email_message_id=email_message_id,
        status=StepStatus.DONE if accepted else StepStatus.WAITING_FOR_HUMAN,
        confidence=confidence,
        threshold=threshold,
        reasoning=why,
        output={"lanes": len(grid), "cannot_parse": cannot, "invalid_values": problems},
    )
    return get_job(job_id)


def needs_text_lane_check(job: ImportJob, text: str | None) -> bool:
    """A mapped lane TABLE whose RFP also has text (email body, attached documents) not yet checked for lanes
    that are missing from the table."""
    return (
        job.dataset == ImportDataset.RFP_LANES
        and job.source_text is None
        and job.status == ImportStatus.MAPPED
        and not (job.extraction or {}).get("text_lanes_checked")
        and bool((text or "").strip())
    )


def _pair(origin: object, destination: object) -> tuple[str, str]:
    return (str(origin or "").strip().upper(), str(destination or "").strip().upper())


def check_text_for_extra_lanes(
    job_id: int, text: str, *, thread_ref: str | None = None, email_message_id: int | None = None
) -> ImportJob:
    """The RFP has a lane table, but the email or an attached document may name more lanes in prose (e.g. two
    urgent lanes in the body, the rest in a PDF table). Claude reads the text for lanes; any whose airport pair
    is not in the table are merged in, and a person confirms all the lanes next to the text before the RFP goes
    on. With no extra lanes the table is used as is. Text lanes are never dropped silently."""
    text = text.strip()[: MAX_EMAIL_CHARS + 200]  # read_email already cut it, with a visible mark
    job = get_job(job_id)
    table = list(job.rows)
    res = structured_call(
        "lane_extraction",
        LaneTextExtraction,
        {"file_name": "the email and its attachments", "text": text},
        node="column_mapper",
        action="llm_check_text_lanes",
        source_ref=_src(job),
        thread_ref=thread_ref,
        import_job_id=job_id,
        email_message_id=email_message_id,
    )
    out = res.output
    from_text = {} if out is None else {_pair(ln.origin, ln.destination): ln for ln in out.lanes}
    in_table = {_pair(r["origin"], r["destination"]) for r in table}
    extras = [ln for p, ln in from_text.items() if any(p) and p not in in_table]

    if out is not None and not extras:
        with session_scope() as s:
            j = one(s, ImportJob, job_id)
            j.extraction = {"text_lanes_checked": True, "extra_lanes": 0, "reason": out.reasoning}
        record_step(
            "column_mapper",
            "text_lanes_checked",
            source_ref=_src(job),
            thread_ref=thread_ref,
            import_job_id=job_id,
            confidence=out.confidence,
            reasoning=f"Checked the email and attachment text for lanes missing from the table: none "
            f"({len(from_text)} lane(s) named in the text, all in the table).",
        )
        return get_job(job_id)

    def table_row(r: dict) -> list[Any]:
        # A table row without requirements takes what the text says about the same lane, if anything.
        said = from_text.get(_pair(r["origin"], r["destination"]))
        return [
            r["origin"],
            r["destination"],
            r["tons"],
            r["max_transit_days"],
            r.get("requirements_text") or (said.requirements_text if said else None),
        ]

    grid = [table_row(r) for r in table] + [[getattr(ln, f) for f in LANE_FIELDS] for ln in extras]
    sources = ["table"] * len(table) + ["text"] * len(extras)
    if out is None:
        reason = (
            f"Claude could not check the email and attachment text for lanes missing from the table "
            f"({res.error or 'no answer'}). The {len(table)} table lane(s) are below: check the text for "
            "any others and add them."
        )
        confidence = 0.0
    else:
        pairs = ", ".join(f"{ln.origin or '?'} → {ln.destination or '?'}" for ln in extras)
        reason = (
            f"The table has {len(table)} lane(s); the email or attachment text names {len(extras)} more that "
            f"are not in it ({pairs}). All {len(grid)} are below, the extra ones marked 'from text'. " + out.reasoning
        )
        confidence = out.confidence
    skipped = len(job.validation_errors)
    if skipped:
        reason += (
            f" Note: {skipped} table value(s) failed validation, so those rows are not listed; add them if needed."
        )
    with session_scope() as s:
        j = one(s, ImportJob, job_id)
        j.headers = LANE_FIELDS
        j.mapping = {f: f for f in LANE_FIELDS}
        j.mapping_methods = {f: MappingMethod.LLM.value for f in LANE_FIELDS}
        j.mapping_confidence = {f: confidence for f in LANE_FIELDS}
        j.mapping_reasoning = {f: reason for f in LANE_FIELDS}
        j.sample_rows = [list(map(_jsonable, r)) for r in grid]
        j.row_count = len(grid)
        j.source_text = text
        _validate_into(j, LANE_FIELDS, grid)
        j.status = ImportStatus.NEEDS_MAPPING_REVIEW
        j.extraction = {
            "cannot_parse": out is None,
            "reason": reason,
            "confidence": confidence,
            "auto_accepted": False,
            "text_lanes_checked": True,
            "merged": True,
            "table_lanes": len(table),
            "extra_lanes": len(extras),
            "lane_sources": sources,
        }
    record_step(
        "column_mapper",
        "text_lanes_merged",
        source_ref=_src(job),
        thread_ref=thread_ref,
        import_job_id=job_id,
        email_message_id=email_message_id,
        status=StepStatus.WAITING_FOR_HUMAN,
        confidence=confidence,
        threshold=job.threshold_used,
        reasoning=reason + " A person confirms the lanes before the RFP goes on.",
        output={"table_lanes": len(table), "extra_lanes": len(extras), "lanes": grid},
    )
    return get_job(job_id)


def apply_lane_rows_decision(
    job_id: int, rows: list[dict[str, Any]], reviewer: str, *, thread_ref: str | None = None
) -> ImportJob:
    """A person confirms or corrects lanes read from text. Every lane must be complete and valid."""
    grid = [[r.get(f) if r.get(f) != "" else None for f in LANE_FIELDS] for r in rows]
    valid, issues = validate_rows(LANE_FIELDS, grid, {f: f for f in LANE_FIELDS}, ImportDataset.RFP_LANES)
    if not grid:
        raise ValueError("Add at least one lane.")
    if issues:
        raise ValueError(
            "; ".join(f"Lane {i.source_row - 1}, {(i.field or '').replace('_', ' ')}: {i.reason}" for i in issues)
        )
    with session_scope() as s:
        job = one(s, ImportJob, job_id)
        job.rows, job.row_count, job.valid_row_count, job.validation_errors = valid, len(valid), len(valid), []
        job.sample_rows = [list(map(_jsonable, r)) for r in grid]
        job.mapping_methods = {f: MappingMethod.HUMAN.value for f in LANE_FIELDS}
        job.mapping_confidence = {f: 1.0 for f in LANE_FIELDS}
        job.status = ImportStatus.MAPPED
    record_step(
        "column_mapper",
        "human_lanes_decision",
        actor=Actor.HUMAN,
        thread_ref=thread_ref,
        source_ref=f"human:{reviewer}",
        import_job_id=job_id,
        reasoning=f"{reviewer} confirmed {len(valid)} lane(s) read from the text.",
        output={"lanes": valid},
    )
    return get_job(job_id)


def load_transit_table(job_id: int) -> int:
    """Add this import's flights to the database and the in-memory routing graph (additive).

    Earlier valid uploads stay valid; for an origin→destination pair in several of them the newest
    upload wins (see tools/routing/graph.py). Returns the number of flights in this upload.
    """
    with session_scope() as s:
        job = one(s, ImportJob, job_id)
        if job.status != ImportStatus.MAPPED or job.dataset != ImportDataset.TRANSIT_TABLE:
            raise ValueError("Import is not a mapped transit table.")
        if s.exec(select(Flight.id).where(Flight.import_job_id == job_id)).first() is not None:
            return len(job.rows)  # already loaded (e.g. a repeated mapping decision)
        for r in job.rows:
            s.add(
                Flight(
                    import_job_id=job_id,
                    source_row=r["source_row"],
                    origin=r["origin"],
                    destination=r["destination"],
                    transit_days=r["transit_days"],
                    services=r["services"],
                )
            )
        n = len(job.rows)
    graph = add_transit_table(job_id)
    shadowed = graph.total.get(job_id, 0) - graph.in_use.get(job_id, 0)
    record_step(
        "ingest",
        "load_transit_table",
        source_ref=f"file:{job.file_name}",
        import_job_id=job_id,
        thread_ref="inbox",
        actor=Actor.SYSTEM,
        reasoning=(
            f"Added {n} flights to the routing graph; it now has {graph.flight_count} flights from "
            f"{len(graph.tables)} valid table(s). Where this file and an older one cover the same "
            "origin→destination pair, this file's flights are used"
            + (f" ({shadowed} of this file's flights are hidden by a newer table)." if shadowed else ".")
        ),
        output={"flights": n, "flights_in_graph": graph.flight_count, "valid_tables": list(graph.tables)},
    )
    return n


def session_job(s: Session, job_id: int) -> ImportJob:
    return one(s, ImportJob, job_id)
