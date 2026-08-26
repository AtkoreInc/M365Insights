"""Collector parsing and pseudonymization detection (ADR-0003)."""
from m365insights.modules.copilot_adoption.collector import parse
from m365insights.platform.graph.collector import looks_pseudonymized

CSV = (
    "Report Refresh Date,User Principal Name,Display Name,Department,"
    "Last Activity Date,Microsoft Teams Copilot Last Activity Date,"
    "Word Copilot Last Activity Date\n"
    "2026-08-23,alice@contoso.com,Alice A,Finance,2026-08-22,2026-08-22,\n"
    "2026-08-23,bob@contoso.com,Bob B,Sales,,,\n"
)


def test_parses_expected_columns():
    rows = parse(CSV)
    assert len(rows) == 2
    assert rows[0]["user_principal_name"] == "alice@contoso.com"
    assert rows[0]["department"] == "Finance"
    assert rows[0]["teams_last_activity_date"] == "2026-08-22"


def test_activity_flag():
    rows = parse(CSV)
    assert rows[0]["is_active"] == 1
    assert rows[1]["is_active"] == 0, "no activity dates means inactive"
    assert all(r["is_licensed"] == 1 for r in rows)


def test_unknown_columns_are_ignored_not_fatal():
    csv_text = CSV.replace("Department", "Some New Microsoft Column")
    rows = parse(csv_text)
    assert len(rows) == 2, "an unmapped header must not fail the run"
    assert rows[0]["department"] is None


def test_bom_and_bytes_input():
    assert len(parse(("\ufeff" + CSV).encode("utf-8"))) == 2


def test_rows_without_identifier_are_skipped():
    rows = parse("User Principal Name,Display Name\n,\n")
    assert rows == []


def test_pseudonymization_detected():
    concealed = [{"user_principal_name": "A1B2C3D4E5F60718293A4B5C6D7E8F90"}]
    assert looks_pseudonymized(concealed) is True
    assert looks_pseudonymized([{"user_principal_name": "alice@contoso.com"}]) is False
