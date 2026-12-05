"""Value validation for mapped rows (design §6.2 step 5). Failing rows are reported, never dropped silently."""

from typing import Any

from pydantic import ValidationError

from ai_workflows.tools.imports.services import parse_service_list
from models.domain.enums import ImportDataset
from models.imports.rows import LaneRow, PricingRow, TransitRow, ValidationIssue

ROW_MODELS = {
    ImportDataset.RFP_LANES: LaneRow,
    ImportDataset.TRANSIT_TABLE: TransitRow,
    ImportDataset.PRICING_REPLY: PricingRow,
}


def _num(v: Any) -> Any:
    if isinstance(v, str):
        s = v.strip().replace(",", "").replace("$", "")
        for unit in ("tons", "ton", "t", "days", "day", "d"):
            if s.lower().endswith(unit):
                s = s[: -len(unit)].strip()
                break
        return s
    return v


def validate_rows(
    headers: list[str], rows: list[list[Any]], mapping: dict[str, str | None], dataset: ImportDataset
) -> tuple[list[dict[str, Any]], list[ValidationIssue]]:
    model = ROW_MODELS[dataset]
    index = {fld: headers.index(h) for h, fld in mapping.items() if fld is not None and h in headers}
    valid: list[dict[str, Any]] = []
    issues: list[ValidationIssue] = []
    for i, row in enumerate(rows):
        source_row = i + 2  # 1-based, after the header row
        data: dict[str, Any] = {"source_row": source_row}
        for fld, col in index.items():
            v = row[col] if col < len(row) else None
            data[fld] = v
        if dataset == ImportDataset.TRANSIT_TABLE:
            services, unknown = parse_service_list(data.get("services"))
            if unknown:
                issues.append(
                    ValidationIssue(
                        source_row=source_row,
                        field="services",
                        value=", ".join(unknown),
                        reason="Service not in the fixed list",
                    )
                )
                continue
            data["services"] = services
        for k in ("tons", "max_transit_days", "transit_days", "price_per_ton"):
            if k in data:
                data[k] = _num(data[k])
        if dataset == ImportDataset.RFP_LANES and data.get("requirements_text") is None:
            data["requirements_text"] = ""
        if dataset == ImportDataset.PRICING_REPLY and not data.get("currency"):
            data["currency"] = "USD"
        try:
            obj = model.model_validate(data)  # type: ignore[attr-defined]
            valid.append(obj.model_dump(mode="json"))
        except ValidationError as e:
            for err in e.errors():
                bad = str(err["loc"][0]) if err["loc"] else None
                issues.append(
                    ValidationIssue(
                        source_row=source_row,
                        field=bad,
                        value=None if bad is None else str(data.get(bad)),
                        reason=err["msg"],
                    )
                )
    return valid, issues
