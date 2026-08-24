"""Derived trend table.

ADR-0005: aggregates are always reproducible from snapshots. Derived data is
never the system of record.
"""
from __future__ import annotations

from m365insights.platform.storage.db import Database
from m365insights.platform.storage.repositories import utcnow


def rebuild(db: Database) -> str:
    rows = db.query(
        "SELECT reporting_period,"
        " COUNT(*) AS licensed_users,"
        " SUM(is_active) AS active_users,"
        " SUM(CASE WHEN teams_last_activity_date IS NOT NULL THEN 1 ELSE 0 END) AS teams_active,"
        " SUM(CASE WHEN word_last_activity_date IS NOT NULL THEN 1 ELSE 0 END) AS word_active,"
        " SUM(CASE WHEN excel_last_activity_date IS NOT NULL THEN 1 ELSE 0 END) AS excel_active,"
        " SUM(CASE WHEN powerpoint_last_activity_date IS NOT NULL THEN 1 ELSE 0 END) AS powerpoint_active,"
        " SUM(CASE WHEN outlook_last_activity_date IS NOT NULL THEN 1 ELSE 0 END) AS outlook_active"
        " FROM copilot_user_activity GROUP BY reporting_period"
    )
    computed = utcnow()
    with db.write() as conn:
        conn.execute("DELETE FROM copilot_adoption_daily")
        conn.executemany(
            "INSERT INTO copilot_adoption_daily (reporting_period, licensed_users,"
            " active_users, adoption_rate, teams_active, word_active, excel_active,"
            " powerpoint_active, outlook_active, computed_utc)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    r["reporting_period"], r["licensed_users"], r["active_users"] or 0,
                    round((r["active_users"] or 0) / r["licensed_users"], 4)
                    if r["licensed_users"] else 0.0,
                    r["teams_active"], r["word_active"], r["excel_active"],
                    r["powerpoint_active"], r["outlook_active"], computed,
                )
                for r in rows
            ],
        )
    return f"Rebuilt {len(rows)} period(s)"
