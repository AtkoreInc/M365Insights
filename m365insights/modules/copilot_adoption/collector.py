"""Copilot Adoption collector definition.

ADR-0003: the module declares *what* to collect. The platform owns *how*.

Endpoint verified against Microsoft Learn, copilotReportRoot:
getMicrosoft365CopilotUsageUserDetail. Three details matter and are easy to
get wrong:

  1. The function lives under the `copilot/` segment - `copilot/reports/...`,
     not `reports/...`. The latter returns a BadRequest naming the segment.
  2. The default response format is JSON. CSV must be requested explicitly
     with $format=text/csv.
  3. `version` selects the report shape: v1 (default) or v2. v2 is a superset
     adding prompt counts and agent activity.

This API returns data only for users holding a Microsoft 365 Copilot licence.
Unlicensed Copilot Chat usage is not exposed through the reports API at all,
so the portal's figures describe licensed usage only.
"""
from __future__ import annotations

import csv
import io
import logging
import os
from typing import Any

from m365insights.platform.graph.collector import CollectorDefinition

TABLE = "copilot_user_activity"

# v2 by default: it is a superset of v1, adding the prompt counts and agent
# activity the Copilot Chat report needs. Set COPILOT_REPORT_VERSION=v1 to fall
# back to the older shape, in which every prompt column collects as null.
REPORT_VERSION = os.environ.get("COPILOT_REPORT_VERSION", "v2").strip().lower()

# Valid periods differ by version, and the sets are NOT identical:
#   v1: D7, D30, D90, D180, ALL
#   v2: D7, D28, D90, D180, ALL   <- D28, not D30
# D30 against v2 is rejected by Graph and fails the whole run, so the mismatch
# is corrected here rather than surfacing as an opaque BadRequest.
REPORT_PERIOD = os.environ.get("COPILOT_REPORT_PERIOD", "D180").strip().upper()

_V1_PERIODS = ("D7", "D30", "D90", "D180", "ALL")
_V2_PERIODS = ("D7", "D28", "D90", "D180", "ALL")
# Nearest equivalent when a period is valid in one version but not the other.
_PERIOD_EQUIVALENT = {("v2", "D30"): "D28", ("v1", "D28"): "D30"}


def resolve_period(version: str, period: str) -> tuple[str, str | None]:
    """Return (period, warning). Never raises: an unusable period falls back to
    D180, which is valid in both versions, rather than failing collection."""
    valid = _V2_PERIODS if version == "v2" else _V1_PERIODS
    if period in valid:
        return period, None

    substitute = _PERIOD_EQUIVALENT.get((version, period))
    if substitute:
        return substitute, (
            f"COPILOT_REPORT_PERIOD={period} is not valid for report version "
            f"{version}; using {substitute} instead.")
    return "D180", (
        f"COPILOT_REPORT_PERIOD={period} is not valid for report version "
        f"{version}; falling back to D180. Valid values: {', '.join(valid)}.")


REPORT_PERIOD, _period_warning = resolve_period(REPORT_VERSION, REPORT_PERIOD)
if _period_warning:
    logging.getLogger(__name__).warning(_period_warning)

COLUMNS = (
    "reporting_period", "collected_utc", "run_id",
    "user_key", "display_name", "user_principal_name", "department",
    "last_activity_date", "teams_last_activity_date", "word_last_activity_date",
    "excel_last_activity_date", "powerpoint_last_activity_date",
    "outlook_last_activity_date", "onenote_last_activity_date",
    "loop_last_activity_date", "copilot_chat_last_activity_date",
    "report_period", "report_refresh_date",
    "prompts_all_apps", "prompts_chat_work", "prompts_chat_web",
    "active_usage_days", "chat_work_last_activity_date",
    "chat_web_last_activity_date", "m365_copilot_last_activity_date",
    "edge_last_activity_date", "agent_last_activity_date",
    "is_licensed", "is_active",
)

# Graph CSV headers, normalised to lowercase alphanumerics, mapped to columns.
# Unmapped headers are ignored rather than failing the run, so a Microsoft
# column rename degrades gracefully instead of breaking collection.
_FIELD_MAP = {
    # --- v1 ---
    "reportrefreshdate": "report_refresh_date",
    "userprincipalname": "user_principal_name",
    "displayname": "display_name",
    "lastactivitydate": "last_activity_date",
    "copilotchatlastactivitydate": "copilot_chat_last_activity_date",
    "microsoftteamscopilotlastactivitydate": "teams_last_activity_date",
    "wordcopilotlastactivitydate": "word_last_activity_date",
    "excelcopilotlastactivitydate": "excel_last_activity_date",
    "powerpointcopilotlastactivitydate": "powerpoint_last_activity_date",
    "outlookcopilotlastactivitydate": "outlook_last_activity_date",
    "onenotecopilotlastactivitydate": "onenote_last_activity_date",
    "loopcopilotlastactivitydate": "loop_last_activity_date",
    "reportperiod": "report_period",
    # --- v2 additions ---
    "promptssubmittedforallapps": "prompts_all_apps",
    "promptssubmittedforcopilotchatwork": "prompts_chat_work",
    "promptssubmittedforcopilotchatweb": "prompts_chat_web",
    "activeusagedaysforallapps": "active_usage_days",
    "copilotchatworklastactivitydate": "chat_work_last_activity_date",
    "copilotchatweblastactivitydate": "chat_web_last_activity_date",
    "microsoft365copilotlastactivitydate": "m365_copilot_last_activity_date",
    "edgelastactivitydate": "edge_last_activity_date",
    "copilotagentlastactivitydate": "agent_last_activity_date",
}

# Any of these carrying a date means the user was active in the period.
_ACTIVITY_FIELDS = (
    "last_activity_date", "copilot_chat_last_activity_date",
    "teams_last_activity_date", "word_last_activity_date",
    "excel_last_activity_date", "powerpoint_last_activity_date",
    "outlook_last_activity_date", "onenote_last_activity_date",
    "loop_last_activity_date", "chat_work_last_activity_date",
    "chat_web_last_activity_date", "m365_copilot_last_activity_date",
    "edge_last_activity_date", "agent_last_activity_date",
)

_INT_FIELDS = ("prompts_all_apps", "prompts_chat_work", "prompts_chat_web",
               "active_usage_days")


def _normalize(header: str) -> str:
    return "".join(ch for ch in (header or "").lower() if ch.isalnum())


def _to_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def parse(raw: Any) -> list[dict]:
    """Parse the usage report into schema rows. Accepts CSV or JSON."""
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8-sig", "replace")

    if isinstance(raw, dict):
        records: list[dict] = [
            {_normalize(k): v for k, v in record.items()}
            for record in raw.get("value", [])
        ]
    else:
        text = str(raw).lstrip("\ufeff").strip()
        if text.startswith("{") or text.startswith("["):
            # The endpoint defaults to JSON; handle it even though the
            # collector requests CSV explicitly.
            import json

            payload = json.loads(text)
            values = payload.get("value", []) if isinstance(payload, dict) else payload
            records = [{_normalize(k): v for k, v in item.items()} for item in values]
        else:
            reader = csv.DictReader(io.StringIO(text))
            records = [
                {_normalize(k): v for k, v in record.items()} for record in reader
            ]

    rows: list[dict] = []
    for record in records:
        row: dict[str, Any] = {column: None for column in COLUMNS}
        for source, target in _FIELD_MAP.items():
            if source in record:
                value = record[source]
                value = value.strip() if isinstance(value, str) else value
                row[target] = value if value not in ("", None) else None

        for field in _INT_FIELDS:
            row[field] = _to_int(row[field])

        upn = row.get("user_principal_name")
        row["user_key"] = upn or row.get("display_name") or ""
        if not row["user_key"]:
            continue

        # Presence in this report means the user holds a Copilot licence:
        # the API returns licensed users only.
        row["is_licensed"] = 1
        row["is_active"] = 1 if any(row.get(f) for f in _ACTIVITY_FIELDS) else 0
        rows.append(row)
    return rows


def _endpoint() -> str:
    """The `copilot/` segment is required, and CSV must be requested."""
    return (
        f"copilot/reports/getMicrosoft365CopilotUsageUserDetail"
        f"(period='{REPORT_PERIOD}', version='{REPORT_VERSION}')"
        f"?$format=text/csv"
    )


DEFINITION = CollectorDefinition(
    module="copilot_adoption",
    dataset="copilot_user_activity",
    graph_endpoint=_endpoint(),
    graph_version="v1.0",
    permissions=("Reports.Read.All",),
    period=REPORT_PERIOD,
    schedule="daily",
    key_fields=("reporting_period", "user_key"),
    retention="user_detail",
    table=TABLE,
    columns=COLUMNS,
    parser=parse,
    relook_days=0,
)
