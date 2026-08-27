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

    apps = [("Copilot Chat", "chat_active"),
            ("Teams", "teams_active"), ("Word", "word_active"),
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


def load_chat_usage(db: Database, period: str | None = None) -> dict[str, Any]:
    """Copilot Chat adoption over time. Aggregate only, so Viewers may see it.

    Scope caveat, restated from the collector: the usage report covers users who
    hold a Microsoft 365 Copilot licence. Unlicensed Copilot Chat usage is not
    exposed by the reports API, so these figures describe licensed chat usage
    and are not a tenant-wide chat total.

    Prompt columns are null under report version v1 and populate under v2.
    """
    trend = db.query(
        "SELECT reporting_period, licensed_users, chat_active, chat_work_active,"
        " chat_web_active, prompts_chat_work_total, prompts_chat_web_total"
        " FROM copilot_adoption_daily ORDER BY reporting_period"
    )

    rows = []
    for record in trend:
        licensed = record["licensed_users"] or 0
        chat_active = record["chat_active"] or 0
        work = record["prompts_chat_work_total"]
        web = record["prompts_chat_web_total"]
        rows.append({
            "reporting_period": record["reporting_period"],
            "chat_active": chat_active,
            "chat_work_active": record["chat_work_active"] or 0,
            "chat_web_active": record["chat_web_active"] or 0,
            "chat_adoption_rate": round(chat_active / licensed, 4) if licensed else 0.0,
            # None + None must stay None: a zero here would claim no prompts
            # were submitted when in fact none were collected.
            "prompts_total": None if work is None and web is None
                             else (work or 0) + (web or 0),
        })

    current = rows[-1] if rows else None
    prior = rows[-2] if len(rows) > 1 else None

    def _delta(key: str) -> float | None:
        if not current or not prior or not prior.get(key):
            return None
        return round((current[key] - prior[key]) / prior[key] * 100, 1)

    kpis = []
    if current:
        kpis = [
            {"key": "chat_active", "label": "Chat Users",
             "value": current["chat_active"], "delta": _delta("chat_active")},
            {"key": "chat_adoption_rate", "label": "Chat Adoption",
             "value": f"{current['chat_adoption_rate'] * 100:.1f}%",
             "delta": _delta("chat_adoption_rate")},
            {"key": "prompts_total", "label": "Chat Prompts",
             "value": current["prompts_total"]
                      if current["prompts_total"] is not None else "Not collected",
             "delta": _delta("prompts_total")},
        ]

    return {
        "period": current["reporting_period"] if current else None,
        "rows": rows,
        "kpis": kpis,
        "chart": {
            "labels": [r["reporting_period"] for r in rows],
            "series": [
                {"label": "Chat Users (work)",
                 "data": [r["chat_work_active"] for r in rows]},
                {"label": "Chat Users (web)",
                 "data": [r["chat_web_active"] for r in rows]},
            ],
        },
    }


def load_top_users(db: Database, period: str | None = None) -> dict[str, Any]:
    """Most active licensed users for the period.

    This is per-user activity, so ADR-0004 restricts it to Analyst and above.
    It is an adoption view - who is getting value from the licence - and ranks
    use of a tool, not people. Prompt counts are null under report version v1,
    in which case the ranking falls back to breadth of app usage.
    """
    target = period or _latest_period(db)
    if not target:
        return {"period": None, "rows": [], "kpis": [], "chart": None}

    rows = db.query(
        "SELECT display_name, user_principal_name, department,"
        " prompts_all_apps, active_usage_days, last_activity_date,"
        " ((CASE WHEN teams_last_activity_date IS NOT NULL THEN 1 ELSE 0 END)"
        " + (CASE WHEN word_last_activity_date IS NOT NULL THEN 1 ELSE 0 END)"
        " + (CASE WHEN excel_last_activity_date IS NOT NULL THEN 1 ELSE 0 END)"
        " + (CASE WHEN powerpoint_last_activity_date IS NOT NULL THEN 1 ELSE 0 END)"
        " + (CASE WHEN outlook_last_activity_date IS NOT NULL THEN 1 ELSE 0 END)"
        " + (CASE WHEN copilot_chat_last_activity_date IS NOT NULL"
        "         OR chat_work_last_activity_date IS NOT NULL"
        "         OR chat_web_last_activity_date IS NOT NULL THEN 1 ELSE 0 END))"
        " AS apps_used"
        " FROM copilot_user_activity"
        " WHERE reporting_period = ? AND is_active = 1"
        " ORDER BY COALESCE(prompts_all_apps, -1) DESC, apps_used DESC,"
        " COALESCE(active_usage_days, 0) DESC, display_name"
        " LIMIT 50",
        (target,),
    )

    ranked = []
    for position, record in enumerate(rows, start=1):
        item = dict(record)
        item["rank"] = position
        ranked.append(item)

    return {
        "period": target,
        "rows": ranked,
        "kpis": [],
        "chart": {
            "labels": [r["display_name"] or r["user_principal_name"]
                       for r in ranked[:15]],
            "series": [{
                "label": "Prompts submitted",
                "data": [r["prompts_all_apps"] or 0 for r in ranked[:15]],
            }],
        },
    }


def load_user_detail(db: Database, period: str | None = None) -> dict[str, Any]:
    """Per-user detail. ADR-0004 restricts this to Analyst and above."""
    target = period or _latest_period(db)
    rows = db.query(
        "SELECT display_name, user_principal_name, department, last_activity_date,"
        " teams_last_activity_date, word_last_activity_date,"
        " excel_last_activity_date, powerpoint_last_activity_date,"
        " outlook_last_activity_date, copilot_chat_last_activity_date,"
        " prompts_chat_work, prompts_chat_web, is_active"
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
        key="chat_usage",
        title="Copilot Chat Usage",
        description="Copilot Chat adoption and prompt volume among licensed "
                    "users. Excludes unlicensed chat, which Graph does not report.",
        visualization="trend_line",
        loader=load_chat_usage,
        columns=(
            Column("reporting_period", "Period", "date"),
            Column("chat_active", "Chat Users", "number"),
            Column("chat_work_active", "Work Chat", "number"),
            Column("chat_web_active", "Web Chat", "number"),
            Column("chat_adoption_rate", "Chat Adoption", "percent"),
            Column("prompts_total", "Prompts", "number"),
        ),
        kpis=(
            KpiTile("chat_active", "Chat Users"),
            KpiTile("chat_adoption_rate", "Chat Adoption", kind="percent"),
            KpiTile("prompts_total", "Chat Prompts"),
        ),
        minimum_role=Role.VIEWER,
    ),
    ReportDefinition(
        module=MODULE,
        key="top_users",
        title="Most Active Users",
        description="The 50 most active licensed users for the period, ranked "
                    "by prompts submitted and breadth of Copilot use.",
        visualization="bar",
        loader=load_top_users,
        columns=(
            Column("rank", "#", "number"),
            Column("display_name", "Name"),
            Column("department", "Department"),
            Column("prompts_all_apps", "Prompts", "number"),
            Column("apps_used", "Apps Used", "number"),
            Column("active_usage_days", "Active Days", "number"),
            Column("last_activity_date", "Last Activity", "date"),
        ),
        minimum_role=Role.ANALYST,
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
            Column("copilot_chat_last_activity_date", "Chat", "date"),
            Column("prompts_chat_work", "Work Prompts", "number"),
            Column("prompts_chat_web", "Web Prompts", "number"),
            Column("teams_last_activity_date", "Teams", "date"),
            Column("word_last_activity_date", "Word", "date"),
            Column("excel_last_activity_date", "Excel", "date"),
            Column("powerpoint_last_activity_date", "PowerPoint", "date"),
            Column("outlook_last_activity_date", "Outlook", "date"),
        ),
        minimum_role=Role.ANALYST,
    ),
)
