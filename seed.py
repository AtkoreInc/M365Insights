"""Seed the database with synthetic rows so the platform can be exercised
end to end before the Entra ID app registration is approved.

This is SYNTHETIC DATA for local development only. It is generated, not
collected, and must never be presented as tenant reporting.
"""
from __future__ import annotations

import random
import sys
from datetime import date, timedelta

from m365insights.config import Config
from m365insights.modules.copilot_adoption import aggregation
from m365insights.modules.copilot_adoption.collector import COLUMNS, TABLE
from m365insights.platform.storage.db import Database
from m365insights.platform.storage.repositories import (RunRepository,
                                                        SnapshotRepository, utcnow)

DEPARTMENTS = ["Infrastructure Systems", "Finance", "Operations", "Sales",
               "Engineering", "Human Resources"]
APP_FIELDS = ["teams_last_activity_date", "word_last_activity_date",
              "excel_last_activity_date", "powerpoint_last_activity_date",
              "outlook_last_activity_date"]


def build_rows(period: str, run_id: int, users: int, adoption: float) -> list[dict]:
    rng = random.Random(f"{period}-seed")
    collected = utcnow()
    rows = []
    for i in range(users):
        active = rng.random() < adoption
        row = {c: None for c in COLUMNS}
        row.update({
            "reporting_period": period,
            "collected_utc": collected,
            "run_id": run_id,
            "user_key": f"user{i:04d}@contoso.example",
            "display_name": f"Sample User {i:04d}",
            "user_principal_name": f"user{i:04d}@contoso.example",
            "department": DEPARTMENTS[i % len(DEPARTMENTS)],
            "last_activity_date": period if active else None,
            "is_licensed": 1,
            "is_active": 1 if active else 0,
        })
        if active:
            for field in APP_FIELDS:
                if rng.random() < 0.45:
                    row[field] = period
        rows.append(row)
    return rows


def main(days: int = 30, users: int = 250) -> None:
    config = Config()
    db = Database(config.resolved_database_path)
    db.migrate()
    runs = RunRepository(db)
    snapshots = SnapshotRepository(db, TABLE)

    total = 0
    for offset in range(days, 0, -1):
        period = (date.today() - timedelta(days=offset)).isoformat()
        run_id = runs.start("copilot_adoption", "copilot_user_activity",
                            "SEED (synthetic data)", "seed", period)
        # Adoption climbs gently over the window.
        adoption = 0.28 + (days - offset) / days * 0.34
        rows = build_rows(period, run_id, users, adoption)
        count = snapshots.replace_period(period, rows, COLUMNS)
        runs.finish(run_id, "success", row_count=count)
        total += count

    detail = aggregation.rebuild(db)
    print(f"Seeded {total} synthetic rows across {days} periods. {detail}")
    print(f"Database: {config.resolved_database_path}")


if __name__ == "__main__":
    main(*(int(a) for a in sys.argv[1:]))
