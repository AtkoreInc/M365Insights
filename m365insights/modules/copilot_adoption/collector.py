"""Copilot Adoption collector definition.

ADR-0003: the module declares *what* to collect. The platform owns *how*.

NOTE ON THE ENDPOINT
--------------------
Microsoft's Copilot usage reporting endpoints are still evolving, and ADR-0003
deliberately keeps endpoint paths in collector definitions rather than in the
ADR itself. The endpoint and API version below must be validated against
current Microsoft Graph documentation before first production run, and the
graph_version updated to v1.0 once the endpoint is generally available.
"""
from __future__ import annotations

import csv
import io
from typing import Any

from m365insights.platform.graph.collector import CollectorDefinition

TABLE = "copilot_user_activity"

COLUMNS = (
    "reporting_period", "collected_utc", "run_id",
    "user_key", "display_name", "user_principal_name", "department",
    "last_activity_date", "teams_last_activity_date", "word_last_activity_date",
    "excel_last_activity_date", "powerpoint_last_activity_date",
    "outlook_last_activity_date", "onenote_last_activity_date",
    "loop_last_activity_date", "is_licensed", "is_active",
)

# Maps normalized Graph CSV headers to our schema. Tolerant of Microsoft
# renaming columns: unmapped headers are ignored rather than failing the run.
_FIELD_MAP = {
    "userprincipalname": "user_principal_name",
    "displayname": "display_name",
    "department": "department",
    "lastactivitydate": "last_activity_date",
    "microsoftteamscopilotlastactivitydate": "teams_last_activity_date",
    "wordcopilotlastactivitydate": "word_last_activity_date",
    "excelcopilotlastactivitydate": "excel_last_activity_date",
    "powerpointcopilotlastactivitydate": "powerpoint_last_activity_date",
    "outlookcopilotlastactivitydate": "outlook_last_activity_date",
    "onenotecopilotlastactivitydate": "onenote_last_activity_date",
    "loopcopilotlastactivitydate": "loop_last_activity_date",
}

_APP_DATE_FIELDS = (
    "teams_last_activity_date", "word_last_activity_date",
    "excel_last_activity_date", "powerpoint_last_activity_date",
    "outlook_last_activity_date", "onenote_last_activity_date",
    "loop_last_activity_date",
)


def _normalize(header: str) -> str:
    return "".join(ch for ch in header.lower() if ch.isalnum())


def parse(raw: Any) -> list[dict]:
    """Parse the Graph usage report CSV into schema rows."""
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8-sig")
    if isinstance(raw, dict):  # JSON shape, if the endpoint returns one
        records = raw.get("value", [])
        reader = ({_normalize(k): v for k, v in rec.items()} for rec in records)
    else:
        text = raw.lstrip("\ufeff")
        csv_reader = csv.DictReader(io.StringIO(text))
        reader = (
            {_normalize(k or ""): v for k, v in rec.items()} for rec in csv_reader
        )

    rows: list[dict] = []
    for record in reader:
        row: dict[str, Any] = {c: None for c in COLUMNS}
        for source_key, target in _FIELD_MAP.items():
            if source_key in record:
                row[target] = (record[source_key] or "").strip() or None

        upn = row.get("user_principal_name")
        row["user_key"] = upn or row.get("display_name") or ""
        if not row["user_key"]:
            continue  # a row with no identifier is unusable

        # A user is licensed if they appear in the Copilot usage report at all;
        # active if any Copilot surface shows activity in the period.
        row["is_licensed"] = 1
        row["is_active"] = 1 if any(row.get(f) for f in _APP_DATE_FIELDS) \
            or bool(row.get("last_activity_date")) else 0
        rows.append(row)
    return rows


DEFINITION = CollectorDefinition(
    module="copilot_adoption",
    dataset="copilot_user_activity",
    graph_endpoint="reports/getMicrosoft365CopilotUsageUserDetail(period='D7')",
    graph_version="beta",
    permissions=("Reports.Read.All",),
    period="D7",
    schedule="daily",
    key_fields=("reporting_period", "user_key"),
    retention="user_detail",
    table=TABLE,
    columns=COLUMNS,
    parser=parse,
    relook_days=7,
)
