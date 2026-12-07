"""Plain text from a written request attached to an email: .txt, .docx, or .pdf (gap: the brief's
"unstructured text file" with the shipper's special requirements)."""

import io
import logging

log = logging.getLogger(__name__)

TEXT_EXT = (".txt", ".docx", ".pdf")
MAX_CHARS = 20_000  # a request is a page or two; this keeps a huge attachment from flooding the prompt


def document_text(file_name: str, content: bytes) -> str | None:
    """The file's text, or None if it isn't a supported document or can't be read (e.g. a scanned PDF)."""
    name = file_name.lower()
    kind = next((ext for ext in TEXT_EXT if name.endswith(ext)), None)
    try:
        if name.endswith(".txt"):
            text = content.decode("utf-8", errors="replace")
        elif name.endswith(".docx"):
            from docx import Document

            doc = Document(io.BytesIO(content))
            cells = [c.text for t in doc.tables for r in t.rows for c in r.cells]
            text = "\n".join([p.text for p in doc.paragraphs] + cells)
        elif name.endswith(".pdf"):
            from pypdf import PdfReader

            text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(content)).pages)
        else:
            return None
    except Exception as e:  # corrupt or encrypted file: the email body is still used
        # The file name and the parser's message come from the sender, so neither is logged (log injection).
        log.warning("Could not read an attached %s document (%s)", kind, type(e).__name__)
        return None
    text = text.strip()
    return text[:MAX_CHARS] or None


def request_text(body: str, attachments: list[tuple[str, bytes]]) -> str:
    """The shipper's request: the email body, then the text of each attached document, labelled."""
    parts = [body.strip()] if body and body.strip() else []
    for name, content in attachments:
        text = document_text(name, content)
        if text:
            parts.append(f"--- Attached file: {name} ---\n{text}")
    return "\n\n".join(parts)
