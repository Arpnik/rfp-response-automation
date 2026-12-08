"""ingest: the RFP's import must be mapped; then lanes are created with their lane references."""

from sqlmodel import select

from ai_workflows.nodes._common import set_rfp, wait_for_human
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import one
from ai_workflows.tools.imports.service import check_text_for_extra_lanes, needs_text_lane_check
from ai_workflows.tools.references.codes import lane_ref
from models.db.tables import ImportJob, Lane, Rfp
from models.domain.enums import CheckpointType, ImportStatus, LaneStatus, RfpStatus
from models.workflow.state import RfpWorkflowState


def ingest(state: RfpWorkflowState) -> dict:
    with session_scope() as s:
        rfp = one(s, Rfp, state.rfp_id)
        job_id = rfp.import_job_id
        job = s.get(ImportJob, job_id) if job_id else None
        status = job.status if job else None

    if job is None:
        record_step(
            "ingest",
            "no_lane_table",
            source_ref=f"rfp:{state.rfp_ref}",
            thread_ref=state.rfp_ref,
            reasoning="The RFP email has no readable lane table; nothing to quote.",
        )
        set_rfp(state.rfp_id, status=RfpStatus.CLOSED)
        return {"outcome": "no_lanes", "branch": "end"}

    while True:
        while status in (ImportStatus.NEEDS_SHEET, ImportStatus.NEEDS_MAPPING_REVIEW):
            decision = wait_for_human(
                state,
                CheckpointType.COLUMN_MAPPING_REVIEW,
                {"import_job_id": job_id, "file_name": job.file_name, "status": status},
                node="ingest",
                reasoning=f"Import of '{job.file_name}' is {status.replace('_', ' ')}.",
            )
            with session_scope() as s:
                status = one(s, ImportJob, job_id).status
            if decision.get("reject"):
                status = ImportStatus.REJECTED
        # A lane table was found; the email or a document may still name lanes that aren't in it. Checked
        # once (the flag is stored on the import, so a resumed run doesn't ask Claude again).
        with session_scope() as s:
            job = one(s, ImportJob, job_id)
            rfp = one(s, Rfp, state.rfp_id)
            check = needs_text_lane_check(job, rfp.raw_text)
            text, email_id, has_lanes = (
                rfp.raw_text,
                rfp.email_message_id,
                bool(s.exec(select(Lane.id).where(Lane.rfp_id == rfp.id)).first()),
            )
        if not check or has_lanes:
            break
        status = ImportStatus(
            check_text_for_extra_lanes(job.id, text or "", thread_ref=state.rfp_ref, email_message_id=email_id).status
        )

    if status == ImportStatus.REJECTED:
        set_rfp(state.rfp_id, status=RfpStatus.CLOSED)
        record_step(
            "ingest",
            "import_rejected",
            source_ref=f"import:{job_id}",
            thread_ref=state.rfp_ref,
            import_job_id=job_id,
            reasoning="The reviewer rejected the file; the RFP is closed.",
        )
        return {"outcome": "import_rejected", "branch": "end"}

    with session_scope() as s:
        rfp = one(s, Rfp, state.rfp_id)
        job = one(s, ImportJob, job_id)
        existing = s.exec(select(Lane).where(Lane.rfp_id == rfp.id)).all()
        if not existing:
            for seq, row in enumerate(job.rows, start=1):
                text = row.get("requirements_text") or ""
                no_column = "requirements_text" not in job.mapping.values() or (job.extraction or {}).get("merged")
                if not text and no_column:
                    text = rfp.raw_text  # no per-lane requirements: the email body applies to every lane
                s.add(
                    Lane(
                        rfp_id=rfp.id,
                        seq=seq,
                        lane_ref=lane_ref(rfp.rfp_ref, seq),
                        import_job_id=job_id,
                        source_row=row["source_row"],
                        origin=row["origin"],
                        destination=row["destination"],
                        tons=row["tons"],
                        max_transit_days=row["max_transit_days"],
                        raw_requirements_text=text,
                        status=LaneStatus.PARSED,
                    )
                )
        rfp.status = RfpStatus.IN_PROGRESS
        n = len(job.rows)
        errors = len(job.validation_errors)
        file_name = job.file_name
    if n == 0:
        set_rfp(state.rfp_id, status=RfpStatus.CLOSED)
        record_step(
            "ingest",
            "no_valid_rows",
            source_ref=f"file:{file_name}",
            thread_ref=state.rfp_ref,
            import_job_id=job_id,
            reasoning=f"No valid lane rows ({errors} rows failed validation).",
        )
        return {"outcome": "no_lanes", "branch": "end"}
    record_step(
        "ingest",
        "create_lanes",
        source_ref=f"file:{file_name}",
        thread_ref=state.rfp_ref,
        import_job_id=job_id,
        reasoning=f"Created {n} lanes from the mapped rows, each with a lane reference "
        f"({lane_ref(state.rfp_ref, 1)} …). {errors} row(s) failed validation and are shown to "
        f"the reviewer.",
        output={"lanes": n, "validation_errors": errors},
    )
    return {"import_job_ids": [job_id], "branch": "next"}
