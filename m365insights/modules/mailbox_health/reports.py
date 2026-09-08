"""Mailbox Health report definitions.

The module declares reports; the shared engine renders them (ADR-0006).
"""
from __future__ import annotations

from typing import Any

from m365insights.platform.auth.roles import Role
from m365insights.platform.reporting.definitions import (Column, KpiTile,
                                                         ReportDefinition)
from m365insights.platform.storage.db import Database

MODULE = "mailbox_health"

BYTES_PER_GB = 1024 ** 3

# How many mailboxes the utilisation report lists.
TOP_N = 10

# A mailbox at or above this share of its capacity is treated as at risk.
AT_RISK_PERCENT = 90.0
WARNING_PERCENT = 75.0


def _latest_period(db: Database) -> str | None:
    row = db.query_one("SELECT MAX(reporting_period) AS p FROM mailbox_usage")
    return row["p"] if row and row["p"] else None


def _gb(value: int | None) -> float | None:
    if value in (None, ""):
        return None
    return round(value / BYTES_PER_GB, 2)


def _capacity(record) -> int | None:
    """The mailbox ceiling, in bytes.

    Prohibit-send-receive is the true capacity: the point at which the mailbox
    stops accepting mail. Tenants that leave it unset fall back to the lower
    quotas rather than losing the row to a null denominator.
    """
    for key in ("prohibit_send_receive_quota_bytes",
                "prohibit_send_quota_bytes",
                "warning_quota_bytes"):
        value = record[key] if key in record.keys() else None
        if value:
            return value
    return None


def _shape(record) -> dict[str, Any]:
    used = record["storage_used_bytes"]
    quota = _capacity(record)
    # A missing quota must not become 100% or 0%: both would be a claim the
    # data does not support. It stays null and renders as an em dash.
    percent = round(used / quota * 100, 1) if used is not None and quota else None
    return {
        "display_name": record["display_name"],
        "user_principal_name": record["user_principal_name"],
        "used_gb": _gb(used),
        "quota_gb": _gb(quota),
        "percent_used": percent,
        "item_count": record["item_count"],
        "last_activity_date": record["last_activity_date"],
    }


def _active_rows(db: Database, target: str) -> list[dict[str, Any]]:
    """Every non-deleted mailbox for the period, shaped for reporting."""
    records = db.query(
        "SELECT display_name, user_principal_name, storage_used_bytes,"
        " warning_quota_bytes, prohibit_send_quota_bytes,"
        " prohibit_send_receive_quota_bytes, item_count, last_activity_date"
        " FROM mailbox_usage"
        " WHERE reporting_period = ? AND is_deleted = 0",
        (target,),
    )
    return [_shape(r) for r in records]


def load_top_mailboxes(db: Database, period: str | None = None) -> dict[str, Any]:
    """The fullest mailboxes for the period.

    Per-user detail, so ADR-0004 restricts it to Analyst and above. Sorting is
    done in Python rather than SQL because the percentage is derived from a
    quota that falls back across three columns.
    """
    target = period or _latest_period(db)
    if not target:
        return {"period": None, "rows": [], "kpis": [], "chart": None}

    rows = _active_rows(db, target)
    # Mailboxes with no usable quota cannot be ranked by fullness. They sort
    # last rather than being dropped, so they stay visible as a data gap.
    rows.sort(key=lambda r: (r["percent_used"] is None,
                             -(r["percent_used"] or 0)))
    top = rows[:TOP_N]

    measured = [r for r in rows if r["percent_used"] is not None]
    at_risk = [r for r in measured if r["percent_used"] >= AT_RISK_PERCENT]
    warning = [r for r in measured
               if WARNING_PERCENT <= r["percent_used"] < AT_RISK_PERCENT]

    kpis = [
        {"key": "at_risk", "label": f"At Risk ({AT_RISK_PERCENT:.0f}%+)",
         "value": len(at_risk), "delta": None},
        {"key": "warning", "label": f"Approaching ({WARNING_PERCENT:.0f}%+)",
         "value": len(warning), "delta": None},
        {"key": "measured", "label": "Mailboxes Measured",
         "value": len(measured), "delta": None},
    ]

    return {
        "period": target,
        "rows": top,
        "kpis": kpis,
        "chart": {
            "labels": [r["display_name"] or r["user_principal_name"] for r in top],
            "series": [{
                "label": "Percent used",
                "data": [r["percent_used"] or 0 for r in top],
            }],
        },
    }


def load_mailboxes_at_risk(db: Database, period: str | None = None) -> dict[str, Any]:
    """Every mailbox at or above the at-risk threshold, not just the top ten.

    The actionable worklist: the top ten is a dashboard view, this is what gets
    exported or emailed when someone has to go and fix them.
    """
    target = period or _latest_period(db)
    if not target:
        return {"period": None, "rows": [], "kpis": [], "chart": None}

    rows = [r for r in _active_rows(db, target)
            if r["percent_used"] is not None
            and r["percent_used"] >= AT_RISK_PERCENT]
    rows.sort(key=lambda r: -r["percent_used"])

    return {
        "period": target,
        "rows": rows,
        "kpis": [
            {"key": "at_risk", "label": f"At Risk ({AT_RISK_PERCENT:.0f}%+)",
             "value": len(rows), "delta": None},
        ],
        "chart": None,
    }


_DETAIL_COLUMNS = (
    Column("display_name", "DisplayName"),
    Column("user_principal_name", "UserPrincipalName"),
    Column("used_gb", "UsedGB", "number"),
    Column("quota_gb", "QuotaGB", "number"),
    Column("percent_used", "PercentUsed", "number"),
)


DEFINITIONS = (
    ReportDefinition(
        module=MODULE,
        key="top_mailboxes",
        title="Top Mailbox Utilisation",
        description=f"The {TOP_N} fullest mailboxes for the period, with the "
                    "count approaching or over quota.",
        visualization="bar",
        loader=load_top_mailboxes,
        columns=_DETAIL_COLUMNS,
        kpis=(
            KpiTile("at_risk", f"At Risk ({AT_RISK_PERCENT:.0f}%+)",
                    higher_is_better=False),
            KpiTile("warning", f"Approaching ({WARNING_PERCENT:.0f}%+)",
                    higher_is_better=False),
            KpiTile("measured", "Mailboxes Measured"),
        ),
        minimum_role=Role.ANALYST,
    ),
    ReportDefinition(
        module=MODULE,
        key="at_risk",
        title="Mailboxes At Risk",
        description=f"Every mailbox at or above {AT_RISK_PERCENT:.0f}% of its "
                    "quota. The full worklist, not just the top ten.",
        visualization="table",
        loader=load_mailboxes_at_risk,
        columns=_DETAIL_COLUMNS,
        minimum_role=Role.ANALYST,
    ),
)
