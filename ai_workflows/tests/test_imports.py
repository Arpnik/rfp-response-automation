from pathlib import Path

from ai_workflows.tools.imports.mapping import mapping_problems, match_headers, normalize_header
from ai_workflows.tools.imports.reader import list_sheets, read_sheet
from ai_workflows.tools.imports.validate import validate_rows
from models.domain.enums import ImportDataset, Service

DATA = Path(__file__).resolve().parents[2] / "data" / "Air_Freight_RFP_Mock_Data.xlsx"
RFP = ImportDataset.RFP_LANES
TT = ImportDataset.TRANSIT_TABLE


def test_sample_sheets_listed():
    assert list_sheets(DATA.read_bytes(), DATA.name) == ["Shipper RFP", "Transit Table"]


def test_sample_rfp_headers_map_deterministically():
    sheet = read_sheet(DATA.read_bytes(), DATA.name, "Shipper RFP")
    m = match_headers(sheet.headers, RFP)
    assert not m.unmatched
    assert m.mapping == {
        "Origin (airport)": "origin",
        "Destination (airport)": "destination",
        "Tons of freight": "tons",
        "Maximum transit time (days)": "max_transit_days",
        "Shipper email / special requirements": "requirements_text",
    }
    assert mapping_problems(m.mapping, m.confidence, 0.85, RFP) == []
    rows, issues = validate_rows(sheet.headers, sheet.rows, m.mapping, RFP)
    assert len(rows) == 100 and not issues
    assert rows[0]["origin"] == "FAI" and rows[0]["source_row"] == 2


def test_transit_table_maps_and_parses_services():
    sheet = read_sheet(DATA.read_bytes(), DATA.name, "Transit Table")
    m = match_headers(sheet.headers, TT)
    assert not m.unmatched
    rows, issues = validate_rows(sheet.headers, sheet.rows, m.mapping, TT)
    assert len(rows) == 100 and not issues
    assert rows[0]["services"] == [Service.FRAGILE_HANDLING, Service.OVERSIZED_CARGO]


def test_renamed_and_reordered_headers_csv():
    csv = b"Max TT (days),To,From,Weight (tonnes),Remarks\n10,CDG,JFK,5.5,fragile items\n"
    sheet = read_sheet(csv, "rfp.csv")
    m = match_headers(sheet.headers, RFP)
    assert m.mapping["From"] == "origin" and m.mapping["To"] == "destination"
    assert m.mapping["Weight (tonnes)"] == "tons" and m.mapping["Max TT (days)"] == "max_transit_days"
    rows, _ = validate_rows(sheet.headers, sheet.rows, m.mapping, RFP)
    assert rows[0] == {
        "source_row": 2,
        "origin": "JFK",
        "destination": "CDG",
        "tons": 5.5,
        "max_transit_days": 10,
        "requirements_text": "fragile items",
    }


def test_unknown_headers_left_for_llm():
    m = match_headers(["Gateway A", "Gateway B", "Payload", "Promise"], RFP)
    assert m.unmatched == ["Gateway A", "Gateway B", "Payload", "Promise"]
    assert "Required field 'origin' has no column." in mapping_problems(m.mapping, m.confidence, 0.85, RFP)


def test_low_confidence_and_duplicates_flagged():
    probs = mapping_problems(
        {"A": "origin", "B": "origin", "C": "destination", "D": "tons", "E": "max_transit_days"},
        {"A": 1, "B": 1, "C": 0.5, "D": 1, "E": 1},
        0.85,
        RFP,
    )
    assert any("both" in p for p in probs) and any("below" in p for p in probs)


def test_bad_values_reported_not_dropped():
    csv = b"Origin,Destination,Tons,Max transit\nJFKX,CDG,5,3\nJFK,CDG,abc,3\nJFK,CDG,4,2\n"
    sheet = read_sheet(csv, "x.csv")
    m = match_headers(sheet.headers, RFP)
    rows, issues = validate_rows(sheet.headers, sheet.rows, m.mapping, RFP)
    assert len(rows) == 1
    assert {(i.source_row, i.field) for i in issues} == {(2, "origin"), (3, "tons")}


def test_normalize():
    assert normalize_header("Origin (airport)") == "origin"
    assert normalize_header("Tons of freight") == "tons freight"
