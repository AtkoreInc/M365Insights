"""Derived trend table.

ADR-0005: aggregates are always reproducible from snapshots. Derived data is
never the system of record.
"""
from __future__ import annotations

from m365insights.platform.storage.db import Database
from m365insights.platform.storage.repositories import utcnow

_COLUMNS = (
    "reporting_period", "licensed_users", "active_users", "adoption_rate",
    "teams_active", "word_active", "excel_active", "powerpoint_active",
    "outlook_active", "chat_active", "chat_work_active", "chat_web_active",
    "prompts_chat_work_total", "prompts_chat_web_total",
    "prompts_all_apps_total", "computed_utc",
)


def rebuild(db: Database) -> str:
    rows = db.query(
        "SELECT reporting_period,"
        " COUNT(*) AS licensed_users,"
        " SUM(is_active) AS active_users,"
        " SUM(CASE WHEN teams_last_activity_date IS NOT NULL THEN 1 ELSE 0 END) AS teams_active,"
        " SUM(CASE WHEN word_last_activity_date IS NOT NULL THEN 1 ELSE 0 END) AS word_active,"
        " SUM(CASE WHEN excel_last_activity_date IS NOT NULL THEN 1 ELSE 0 END) AS excel_active,"
        " SUM(CASE WHEN powerpoint_last_activity_date IS NOT NULL THEN 1 ELSE 0 END) AS powerpoint_active,"
        " SUM(CASE WHEN outlook_last_activity_date IS NOT NULL THEN 1 ELSE 0 END) AS outlook_active,"
        # Chat activity is reported on three separate dates. A user counts as a
        # chat user if any of them is set: v1 supplies only the first, while v2
        # splits work and web. Counting them separately as well as together
        # keeps the report honest under either report version.
        " SUM(CASE WHEN copilot_chat_last_activity_date IS NOT NULL"
        "           OR chat_work_last_activity_date IS NOT NULL"
        "           OR chat_web_last_activity_date IS NOT NULL"
        "      THEN 1 ELSE 0 END) AS chat_active,"
        " SUM(CASE WHEN chat_work_last_activity_date IS NOT NULL THEN 1 ELSE 0 END) AS chat_work_active,"
        " SUM(CASE WHEN chat_web_last_activity_date IS NOT NULL THEN 1 ELSE 0 END) AS chat_web_active,"
        # SUM over all-null columns yields NULL, which is the wanted signal:
        # "not collected" rather than "zero prompts". Preserved deliberately.
        " SUM(prompts_chat_work) AS prompts_chat_work_total,"
        " SUM(prompts_chat_web) AS prompts_chat_web_total,"
        " SUM(prompts_all_apps) AS prompts_all_apps_total"
        " FROM copilot_user_activity GROUP BY reporting_period"
    )
    computed = utcnow()
    placeholders = ", ".join("?" for _ in _COLUMNS)
    with db.write() as conn:
        conn.execute("DELETE FROM copilot_adoption_daily")
        conn.executemany(
            f"INSERT INTO copilot_adoption_daily ({', '.join(_COLUMNS)})"
            f" VALUES ({placeholders})",
            [
                (
                    r["reporting_period"], r["licensed_users"], r["active_users"] or 0,
                    round((r["active_users"] or 0) / r["licensed_users"], 4)
                    if r["licensed_users"] else 0.0,
                    r["teams_active"], r["word_active"], r["excel_active"],
                    r["powerpoint_active"], r["outlook_active"],
                    r["chat_active"], r["chat_work_active"], r["chat_web_active"],
                    r["prompts_chat_work_total"], r["prompts_chat_web_total"],
                    r["prompts_all_apps_total"], computed,
                )
                for r in rows
            ],
        )
    return f"Rebuilt {len(rows)} period(s)"
