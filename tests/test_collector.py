"""Collector parsing against the documented Copilot report shapes (ADR-0003).

Column names follow Microsoft Learn, copilotReportRoot:
getMicrosoft365CopilotUsageUserDetail.
"""
from m365insights.modules.copilot_adoption.collector import DEFINITION, parse
from m365insights.platform.graph.collector import looks_pseudonymized

V1_HEADER = (
    "Report Refresh Date,User Principal Name,Display Name,Last Activity Date,"
    "Copilot Chat Last Activity Date,Microsoft Teams Copilot Last Activity Date,"
    "Word Copilot Last Activity Date,Excel Copilot Last Activity Date,"
    "PowerPoint Copilot Last Activity Date,Outlook Copilot Last Activity Date,"
    "OneNote Copilot Last Activity Date,Loop Copilot Last Activity Date,Report Period"
)

V1 = (V1_HEADER + "\n"
      "2026-07-03,alice@atkore.com,Alice A,2026-07-02,2026-07-01,2026-07-02,,,,,,,7\n"
      "2026-07-03,bob@atkore.com,Bob B,,,,,,,,,,7\n")


def test_endpoint_uses_the_copilot_segment():
    """Without the copilot/ segment Graph returns BadRequest."""
    assert DEFINITION.graph_endpoint.startswith("copilot/reports/")


def test_endpoint_requests_csv_explicitly():
    """The endpoint defaults to JSON; CSV must be asked for."""
    assert "$format=text/csv" in DEFINITION.graph_endpoint


def test_endpoint_is_generally_available():
    assert DEFINITION.graph_version == "v1.0"


def test_parses_v1_columns():
    rows = parse(V1)
    assert len(rows) == 2
    assert rows[0]["user_principal_name"] == "alice@atkore.com"
    assert rows[0]["report_refresh_date"] == "2026-07-03"
    assert rows[0]["copilot_chat_last_activity_date"] == "2026-07-01"
    assert rows[0]["teams_last_activity_date"] == "2026-07-02"


def test_activity_flags():
    rows = parse(V1)
    assert rows[0]["is_active"] == 1
    assert rows[1]["is_active"] == 0, "no activity dates means inactive"
    # The API returns licensed users only, so presence implies a licence.
    assert all(r["is_licensed"] == 1 for r in rows)


def test_parses_v2_superset():
    header = V1_HEADER + (
        ",Prompts submitted for all apps,Prompts submitted for Copilot Chat (work),"
        "Prompts submitted for Copilot Chat (web),Active Usage Days for all apps,"
        "Copilot Chat (work) Last Activity Date,Copilot Chat (web) Last Activity Date,"
        "Microsoft 365 Copilot Last Activity Date,Edge Last Activity Date,"
        "Copilot Agent Last Activity Date")
    row = ("2026-07-03,alice@atkore.com,Alice A,2026-07-02,,2026-07-02,,,,,,,7,"
           "42,30,12,5,2026-07-02,2026-07-01,2026-07-02,,2026-07-02")
    rows = parse(header + "\n" + row + "\n")
    assert rows[0]["prompts_all_apps"] == 42
    assert rows[0]["prompts_chat_work"] == 30
    assert rows[0]["active_usage_days"] == 5
    assert rows[0]["agent_last_activity_date"] == "2026-07-02"


def test_parses_json_response():
    """The endpoint returns JSON unless CSV is requested."""
    payload = ('{"value":[{"reportRefreshDate":"2026-07-03",'
               '"userPrincipalName":"c@atkore.com","displayName":"C",'
               '"lastActivityDate":"2026-07-02","reportPeriod":"7"}]}')
    rows = parse(payload)
    assert len(rows) == 1
    assert rows[0]["user_principal_name"] == "c@atkore.com"
    assert rows[0]["is_active"] == 1


def test_unknown_column_is_ignored_not_fatal():
    header = V1_HEADER.replace("Display Name", "Some New Microsoft Column")
    rows = parse(header + "\n"
                 "2026-07-03,alice@atkore.com,Alice A,2026-07-02,,,,,,,,,7\n")
    assert len(rows) == 1, "an unmapped header must not fail the run"


def test_bom_and_bytes_input():
    assert len(parse(("\ufeff" + V1).encode("utf-8"))) == 2


def test_rows_without_identifier_are_skipped():
    assert parse("User Principal Name,Display Name\n,\n") == []


def test_numeric_fields_coerced():
    header = V1_HEADER + ",Prompts submitted for all apps"
    rows = parse(header + "\n"
                 "2026-07-03,a@atkore.com,A,2026-07-02,,,,,,,,,7,\n")
    assert rows[0]["prompts_all_apps"] is None, "blank must not become zero"


def test_pseudonymization_detected():
    """Microsoft's own example shows concealed identifiers."""
    concealed = [{"user_principal_name": "E58EEF6A6BBD3D0293CB306D24A42057"}]
    assert looks_pseudonymized(concealed) is True
    assert looks_pseudonymized([{"user_principal_name": "a@atkore.com"}]) is False
