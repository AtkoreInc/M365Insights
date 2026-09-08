"""Mailbox usage collector definition.

ADR-0003: the module declares *what* to collect. The platform owns *how*.

Endpoint: reportRoot: getMailboxUsageDetail. Unlike the Copilot report this
lives directly under `reports/` with no product segment, and it takes no
`version` argument - there is only one report shape.

The permission is Reports.Read.All, which the collection identity already holds
for Copilot adoption (ADR-0004). No new consent is required to add this module.

Sizes arrive as bytes and are stored unchanged; GB and percentages are derived
at read time so the storage convention is never baked into collected data.
"""
from __future__ import annotations

import csv
import io
import os
from typing import Any

from m365insights.platform.graph.collector import CollectorDefinition

TABLE = "mailbox_usage"

# D7 is sufficient: mailbox size is a point-in-time measure, not an activity
# count, so a longer window returns the same current figure per user.
REPORT_PERIOD = os.environ.get("MAILBOX_REPORT_PERIOD", "D7").strip().upper()
_VALID_PERIODS = ("D7", "D30", "D90", "D180")

COLUMNS = (
    "reporting_period", "collected_utc", "run_id",
    "user_key", "display_name", "user_principal_name",
    "is_deleted", "created_date", "last_activity_date", "item_count",
    "storage_used_bytes", "warning_quota_bytes", "prohibit_send_quota_bytes",
    "prohibit_send_receive_quota_bytes", "deleted_item_count",
    "deleted_item_size_bytes", "has_archive", "report_period",
    "report_refresh_date",
)

# Graph CSV headers normalised to lowercase alphanumerics. Unmapped headers are
# ignored rather than failing the run, so a Microsoft column rename degrades
# gracefully instead of breaking collection.
_FIELD_MAP = {
    "reportrefreshdate": "report_refresh_date",
    "userprincipalname": "user_principal_name",
    "displayname": "display_name",
    "isdeleted": "is_deleted",
    "createddate": "created_date",
    "lastactivitydate": "last_activity_date",
    "itemcount": "item_count",
    "storageusedbyte": "storage_used_bytes",
    "issuewarningquotabyte": "warning_quota_bytes",
    "prohibitsendquotabyte": "prohibit_send_quota_bytes",
    "prohibitsendreceivequotabyte": "prohibit_send_receive_quota_bytes",
    "deleteditemcount": "deleted_item_count",
    "deleteditemsizebyte": "deleted_item_size_bytes",
    "hasarchive": "has_archive",
    "reportperiod": "report_period",
    # The JSON representation names the size fields differently from the CSV
    # headers ("storageUsedInBytes" vs "Storage Used (Byte)"). Both are mapped
    # so the parser does not silently drop sizes if the response format changes.
    "storageusedinbytes": "storage_used_bytes",
    "issuewarningquotainbytes": "warning_quota_bytes",
    "prohibitsendquotainbytes": "prohibit_send_quota_bytes",
    "prohibitsendreceivequotainbytes": "prohibit_send_receive_quota_bytes",
    "deleteditemsizeinbytes": "deleted_item_size_bytes",
}

_INT_FIELDS = ("item_count", "storage_used_bytes", "warning_quota_bytes",
               "prohibit_send_quota_bytes",
               "prohibit_send_receive_quota_bytes", "deleted_item_count",
               "deleted_item_size_bytes")

_BOOL_FIELDS = ("is_deleted", "has_archive")


def _normalize(header: str) -> str:
    return "".join(ch for ch in (header or "").lower() if ch.isalnum())


def _to_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _to_bool(value: Any) -> int | None:
    if value in (None, ""):
        return None
    return 1 if str(value).strip().lower() in ("true", "1", "yes") else 0


def parse(raw: Any) -> list[dict]:
    """Parse the mailbox usage report into schema rows. Accepts CSV or JSON."""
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
        for field in _BOOL_FIELDS:
            row[field] = _to_bool(row[field])

        row["is_deleted"] = row["is_deleted"] or 0

        upn = row.get("user_principal_name")
        row["user_key"] = upn or row.get("display_name") or ""
        if not row["user_key"]:
            continue

        rows.append(row)
    return rows


def _endpoint() -> str:
    period = REPORT_PERIOD if REPORT_PERIOD in _VALID_PERIODS else "D7"
    return f"reports/getMailboxUsageDetail(period='{period}')?$format=text/csv"


DEFINITION = CollectorDefinition(
    module="mailbox_health",
    dataset="mailbox_usage",
    graph_endpoint=_endpoint(),
    graph_version="v1.0",
    # Already held by the collection identity for Copilot adoption (ADR-0004).
    permissions=("Reports.Read.All",),
    period=REPORT_PERIOD,
    schedule="daily",
    key_fields=("reporting_period", "user_key"),
    retention="user_detail",
    table=TABLE,
    columns=COLUMNS,
    parser=parse,
    # Mailbox size is a current-state measure, not a restated activity count,
    # so there is nothing to re-look.
    relook_days=0,
)
