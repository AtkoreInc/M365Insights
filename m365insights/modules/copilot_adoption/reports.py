"""Copilot Adoption report definitions.

The module declares reports; the shared engine renders them (ADR-0006).
"""
from __future__ import annotations

from typing import Any

from m365insights.platform.auth.roles import Role
from m365insights.platform.reporting.definitions import (Column, KpiTile,
                                                         ReportDefinition)
from m365insights.platform.storage.db import Database

MODULE = "copilot_adoption"


def _latest_period(db: Database) -> str | None:
    row = db.query_one("SELECT MAX(reporting_period) AS p FROM copilot_adoption_daily")
    return row["p"] if row and row["p"] else None


def load_adoption_trend(db: Database, period: str | None = None) -> dict[str, Any]:
    """Executive KPI + trend view. Aggregate only, so Viewers may see it."""
    trend = db.query(
        "SELECT * FROM copilot_adoption_daily ORDER BY reporting_period"
    )
    current = trend[-1] if trend else None
    prior = trend[-2] if len(trend) > 1 else None

    def _delta(key: str) -> float | None:
        if not current or not prior or prior[key] in (None, 0):
            return None
        return round((current[key] - prior[key]) / prior[key] * 100, 1)

    kpis = []
    if current:
        kpis = [
            {"key": "licensed_users", "label": "Licensed Users",
             "value": current["licensed_users"], "delta": _delta("licensed_users")},
            {"key": "active_users", "label": "Active Users",
             "value": current["active_users"], "delta": _delta("active_users")},
            {"key": "adoption_rate", "label": "Adoption Rate",
             "value": f"{current['adoption_rate'] * 100:.1f}%",
             "delta": _delta("adoption_rate")},
        ]

    return {
        "period": current["reporting_period"] if current else None,
        "rows": trend,
        "kpis": kpis,
        "chart": {
            "labels": [r["reporting_period"] for r in trend],
            "series": [
                {"label": "Licensed Users",
                 "data": [r["licensed_users"] for r in trend]},
                {"label": "Active Users",
                 "data": [r["active_users"] for r in trend]},
            ],
        },
    }


def load_app_breakdown(db: Database, period: str | None = None) -> dict[str, Any]:
    """Which Copilot surfaces are actually being used. Aggregate only."""
    target = period or _latest_period(db)
    row = db.query_one(
        "SELECT * FROM copilot_adoption_daily WHERE reporting_period = ?", (target,)
    ) if target else None

    apps = [("Teams", "teams_active"), ("Word", "word_active"),
            ("Excel", "excel_active"), ("PowerPoint", "powerpoint_active"),
            ("Outlook", "outlook_active")]
    rows = [{"application": label, "active_users": (row[key] if row else 0)}
            for label, key in apps]
    rows.sort(key=lambda r: r["active_users"], reverse=True)

    return {
        "period": target,
        "rows": rows,
        "kpis": [],
        "chart": {
            "labels": [r["application"] for r in rows],
            "series": [{"label": "Active Users",
                        "data": [r["active_users"] for r in rows]}],
        },
    }


def load_user_detail(db: Database, period: str | None = None) -> dict[str, Any]:
    """Per-user detail. ADR-0004 restricts this to Analyst and above."""
    target = period or _latest_period(db)
    rows = db.query(
        "SELECT display_name, user_principal_name, department, last_activity_date,"
        " teams_last_activity_date, word_last_activity_date,"
        " excel_last_activity_date, powerpoint_last_activity_date,"
        " outlook_last_activity_date, is_active"
        " FROM copilot_user_activity WHERE reporting_period = ?"
        " ORDER BY is_active DESC, display_name",
        (target,),
    ) if target else []
    return {"period": target, "rows": rows, "kpis": [], "chart": None}


DEFINITIONS = (
    ReportDefinition(
        module=MODULE,
        key="adoption_trend",
        title="Copilot Adoption Trend",
        description="Licensed users, active users and adoption rate over time.",
        visualization="trend_line",
        loader=load_adoption_trend,
        columns=(
            Column("reporting_period", "Period", "date"),
            Column("licensed_users", "Licensed Users", "number"),
            Column("active_users", "Active Users", "number"),
            Column("adoption_rate", "Adoption Rate", "percent"),
        ),
        kpis=(
            KpiTile("licensed_users", "Licensed Users"),
            KpiTile("active_users", "Active Users"),
            KpiTile("adoption_rate", "Adoption Rate", kind="percent"),
        ),
        minimum_role=Role.VIEWER,
    ),
    ReportDefinition(
        module=MODULE,
        key="app_breakdown",
        title="Copilot Usage by Application",
        description="Active users per Copilot surface for the selected period.",
        visualization="bar",
        loader=load_app_breakdown,
        columns=(
            Column("application", "Application"),
            Column("active_users", "Active Users", "number"),
        ),
        minimum_role=Role.VIEWER,
    ),
    ReportDefinition(
        module=MODULE,
        key="user_detail",
        title="Copilot User Detail",
        description="Per-user Copilot activity. Restricted to Analyst and above.",
        visualization="table",
        loader=load_user_detail,
        columns=(
            Column("display_name", "Name"),
            Column("user_principal_name", "User"),
            Column("department", "Department"),
            Column("last_activity_date", "Last Activity", "date"),
            Column("teams_last_activity_date", "Teams", "date"),
            Column("word_last_activity_date", "Word", "date"),
            Column("excel_last_activity_date", "Excel", "date"),
            Column("powerpoint_last_activity_date", "PowerPoint", "date"),
            Column("outlook_last_activity_date", "Outlook", "date"),
        ),
        minimum_role=Role.ANALYST,
    ),
)
