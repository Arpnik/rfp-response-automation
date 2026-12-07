"""Deterministic sender and shape rules (design §8.4 step 3)."""

import re
from dataclasses import dataclass

from ai_workflows.tools.imports.mapping import match_headers
from ai_workflows.tools.imports.reader import TABLE_SUFFIXES, list_sheets, read_sheet
from models.domain.email import AttachmentData
from models.domain.enums import EmailLabel, ImportDataset
from models.imports.rows import REQUIRED_FIELDS

SPREADSHEET_EXT = TABLE_SUFFIXES  # files a table is read from, including Word/PDF tables and delimited .txt

_RFP_SUBJECT = re.compile(
    r"\b(rfp|rfq|request for (proposal|quot(e|ation))|tender|freight quote|quote request)\b", re.I
)
_LANE_PAIR = re.compile(r"\b[A-Z]{3}\s*(?:-|–|→|->|to)\s*[A-Z]{3}\b")
_FREIGHT_TERMS = re.compile(r"\b(tons?|tonnes?|kg|transit|air ?freight|cargo|shipment|lanes?)\b", re.I)
_QUOTE_ASK = re.compile(r"\b(quote|quotation|pricing|proposal|rates?)\b", re.I)


@dataclass
class RuleDecision:
    label: EmailLabel
    rule: str
    reasoning: str
    evidence: list[dict]
    lane_attachment: str | None = None


def find_lane_table(attachments: list[AttachmentData]) -> tuple[str, str | None] | None:
    """(file name, sheet) of the first attachment whose headers map to the RFP lane fields."""
    for a in attachments:
        if not a.file_name.lower().endswith(SPREADSHEET_EXT):
            continue
        try:
            sheets: list[str | None] = list(list_sheets(a.content, a.file_name)) or [None]
            for sheet in sheets:
                data = read_sheet(a.content, a.file_name, sheet)
                m = match_headers(data.headers, ImportDataset.RFP_LANES)
                mapped = {f for f in m.mapping.values() if f}
                if set(REQUIRED_FIELDS[ImportDataset.RFP_LANES]) <= mapped:
                    return a.file_name, sheet
                # Unusual headers: still a lane table if most columns hold airport codes and numbers.
                if data.rows and _looks_like_lanes(data.rows):
                    return a.file_name, sheet
        except Exception:
            continue
    return None


def has_price_table(file_name: str, content: bytes) -> bool:
    """A pricing-reply attachment to read as a price table. Spreadsheets always are (their columns may need a
    person's mapping); a Word, PDF, or .txt file only if one of its tables has lane-reference and price
    columns, so a signature PDF or a cover letter is never taken for prices."""
    name = file_name.lower()
    if name.endswith((".csv", ".xlsx", ".xlsm", ".xls")):
        return True
    if not name.endswith(SPREADSHEET_EXT):
        return False
    try:
        sheets: list[str | None] = list(list_sheets(content, file_name)) or [None]
        for sheet in sheets:
            mapped = set(
                match_headers(
                    read_sheet(content, file_name, sheet).headers, ImportDataset.PRICING_REPLY
                ).mapping.values()
            )
            if set(REQUIRED_FIELDS[ImportDataset.PRICING_REPLY]) <= mapped:
                return True
    except Exception:
        return False
    return False


def _looks_like_lanes(rows: list[list]) -> bool:
    sample = rows[:10]
    airport_cols = 0
    for c in range(len(sample[0])):
        vals = [r[c] for r in sample if c < len(r) and r[c] is not None]
        if vals and all(isinstance(v, str) and re.fullmatch(r"[A-Z]{3}", v.strip()) for v in vals):
            airport_cols += 1
    return airport_cols >= 2


def apply_rules(
    *, message_id: str, subject: str, body: str, attachments: list[AttachmentData], sender_blocked: bool
) -> RuleDecision | None:
    if sender_blocked:
        return RuleDecision(
            EmailLabel.OTHER, "blocked_sender", "Sender was blocked by a reviewer; logged only and never answered.", []
        )
    lane_table = find_lane_table(attachments)
    if lane_table:
        file_name, sheet = lane_table
        return RuleDecision(
            EmailLabel.RFP,
            "lane_table_attachment",
            f"Attachment '{file_name}'{f' (sheet {sheet})' if sheet else ''} is a lane table "
            f"with origin, destination, tonnage, and transit columns.",
            [{"source_id": message_id, "quote": file_name, "cell": "attachment"}],
            file_name,
        )
    pairs = _LANE_PAIR.findall(body)
    if _RFP_SUBJECT.search(subject) and (pairs or _FREIGHT_TERMS.search(body)):
        m = _RFP_SUBJECT.search(subject)
        assert m is not None  # checked by the caller's condition
        return RuleDecision(
            EmailLabel.RFP,
            "rfp_subject",
            f"Subject says '{m.group(0)}' and the body describes freight lanes.",
            [{"source_id": message_id, "quote": m.group(0), "cell": "subject"}],
        )
    if len(pairs) >= 2 and _FREIGHT_TERMS.search(body) and _QUOTE_ASK.search(body):
        return RuleDecision(
            EmailLabel.RFP,
            "rfp_body",
            f"Body lists {len(pairs)} airport pairs and asks for a quote.",
            [{"source_id": message_id, "quote": p, "cell": "body"} for p in pairs[:5]],
        )
    return None
