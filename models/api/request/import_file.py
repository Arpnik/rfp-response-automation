from pydantic import BaseModel

from models.domain.enums import ImportDataset


class ImportFileRequest(BaseModel):
    """Form fields sent with the uploaded file (multipart)."""

    dataset: ImportDataset
    sheet: str | None = None
    uploaded_by: str = "RFP Response Team"
