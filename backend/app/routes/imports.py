"""POST /imports, GET /imports, GET /imports/{id}, POST /imports/{id}/mapping/decision (design §14)."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlmodel import Session, col, select

from ai_workflows.tools.imports.documents import document_text
from ai_workflows.tools.imports.filenames import safe_file_name
from ai_workflows.tools.imports.reader import table_problem
from ai_workflows.tools.imports.service import (
    apply_lane_rows_decision,
    apply_mapping_decision,
    create_import,
    create_text_import,
    load_transit_table,
    map_sheet,
)
from backend.app.persistence.session import get_session
from backend.app.services import runtime
from backend.app.services.checkpoints import resume_mapping_checkpoints, resume_transit_waiters
from backend.app.services.views import import_job_view
from models.api.request.import_file import ImportFileRequest
from models.api.request.mapping_decision import MappingDecisionRequest
from models.api.response.import_job import ImportJobResponse
from models.config.settings import get_settings
from models.db.tables import ImportJob, Rfp
from models.domain.enums import ImportDataset, ImportSource, ImportStatus

router = APIRouter(prefix="/imports", tags=["imports"])

CHUNK = 1024 * 1024


async def read_limited(file: UploadFile, limit: int) -> bytes:
    """The upload's bytes, read in chunks so an oversized file is refused before it is all in memory."""
    if file.size is not None and file.size > limit:
        raise HTTPException(413, _too_large())
    parts, total = [], 0
    while chunk := await file.read(CHUNK):
        total += len(chunk)
        if total > limit:
            raise HTTPException(413, _too_large())
        parts.append(chunk)
    return b"".join(parts)


def _too_large() -> str:
    return f"The file is larger than {get_settings().max_file_mb:g} MB (MAX_FILE_MB). Upload a smaller file."


def _finish(job: ImportJob) -> ImportJobResponse:
    """A mapped transit table is loaded straight away and any RFP waiting on it resumes."""
    loaded = None
    if job.dataset == ImportDataset.TRANSIT_TABLE and job.status == ImportStatus.MAPPED:
        loaded = load_transit_table(job.id)
        resume_transit_waiters(job.id)
    return import_job_view(job, flights_loaded=loaded)


@router.post("", response_model=ImportJobResponse)
async def upload(
    file: UploadFile = File(...),
    dataset: ImportDataset = Form(...),
    sheet: str | None = Form(None),
    uploaded_by: str = Form("RFP Response Team"),
) -> ImportJobResponse:
    req = ImportFileRequest(dataset=dataset, sheet=sheet or None, uploaded_by=uploaded_by)
    content = await read_limited(file, get_settings().max_file_bytes)
    if not content:
        raise HTTPException(400, "The file is empty.")
    name = safe_file_name(file.filename)
    if problem := table_problem(content, name):
        if req.dataset != ImportDataset.RFP_LANES:
            raise HTTPException(
                422, f"{problem} Upload a table (CSV, Excel, a delimited .txt, or a table in Word/PDF)."
            )
        # An RFP with no table: Claude reads the lanes from the text; a person confirms them next to it.
        text = document_text(name, content)
        if text is None and not name.lower().endswith((".pdf", ".docx")):
            text = content.decode("utf-8", errors="replace")
        job = create_text_import(content, name, text or "", ImportSource.UPLOAD, source_ref=f"upload:{req.uploaded_by}")
        return _finish(job)
    source = ImportSource.TRANSIT_TABLE if req.dataset == ImportDataset.TRANSIT_TABLE else ImportSource.UPLOAD
    job = create_import(content, name, req.dataset, source, source_ref=f"upload:{req.uploaded_by}", sheet=req.sheet)
    return _finish(job)


@router.get("", response_model=list[ImportJobResponse])
def list_imports(s: Session = Depends(get_session)) -> list[ImportJobResponse]:
    return [import_job_view(j) for j in s.exec(select(ImportJob).order_by(col(ImportJob.id).desc()).limit(100)).all()]


@router.get("/{import_id}", response_model=ImportJobResponse)
def get_import(import_id: int, s: Session = Depends(get_session)) -> ImportJobResponse:
    job = s.get(ImportJob, import_id)
    if job is None:
        raise HTTPException(404, "Import not found")
    rfp = s.exec(select(Rfp).where(Rfp.import_job_id == import_id)).first()
    return import_job_view(job, rfp_ref=rfp.rfp_ref if rfp else None)


@router.post("/{import_id}/mapping/decision", response_model=ImportJobResponse)
def mapping_decision(
    import_id: int, req: MappingDecisionRequest, s: Session = Depends(get_session)
) -> ImportJobResponse:
    job = s.get(ImportJob, import_id)
    if job is None:
        raise HTTPException(404, "Import not found")
    thread = s.exec(select(Rfp.rfp_ref).where(Rfp.import_job_id == import_id)).first()
    if job.status == ImportStatus.NEEDS_SHEET:
        if not req.sheet:
            raise HTTPException(400, "Choose a sheet first.")
        job = map_sheet(import_id, req.sheet, thread_ref=thread)
    elif job.source_text is not None and not req.reject:  # lanes read from text: the reviewer sends the lanes
        if req.rows is None:
            raise HTTPException(400, "Send the confirmed lanes.")
        try:
            job = apply_lane_rows_decision(import_id, req.rows, req.reviewer, thread_ref=thread)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
    elif job.status == ImportStatus.NEEDS_MAPPING_REVIEW or req.mapping or req.reject:
        try:
            job = apply_mapping_decision(import_id, req.mapping, req.reviewer, reject=req.reject, thread_ref=thread)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
    if job.status in (ImportStatus.MAPPED, ImportStatus.REJECTED):
        runtime.submit(resume_mapping_checkpoints, import_id, req.reviewer, job.status == ImportStatus.REJECTED)
    return _finish(job)
