"""Remove synthetic seed data from the database.

seed.py generates fake rows for local development. Once real collection
begins, those rows must be removed or the portal will present invented
numbers alongside real ones with no visible difference.

Seed runs are identifiable: seed.py records them with graph_version='seed'.

    python scripts/purge_seed.py          # report what would be removed
    python scripts/purge_seed.py --apply  # remove it
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from m365insights.config import Config  # noqa: E402
from m365insights.modules.copilot_adoption import aggregation  # noqa: E402
from m365insights.platform.storage.db import Database  # noqa: E402


def main(apply: bool = False) -> int:
    config = Config()
    db = Database(config.resolved_database_path)
    db.migrate()

    seed_runs = db.query(
        "SELECT id FROM collection_run WHERE graph_version = 'seed'")
    if not seed_runs:
        print("No synthetic seed data found. The database holds only "
              "collected data.")
        return 0

    ids = [r["id"] for r in seed_runs]
    placeholders = ", ".join("?" for _ in ids)
    rows = db.query_one(
        f"SELECT COUNT(*) AS c FROM copilot_user_activity "
        f"WHERE run_id IN ({placeholders})", ids)
    periods = db.query(
        f"SELECT DISTINCT reporting_period AS p FROM copilot_user_activity "
        f"WHERE run_id IN ({placeholders}) ORDER BY p", ids)

    print(f"Synthetic data found:")
    print(f"  {len(ids)} seed run(s)")
    print(f"  {rows['c']} row(s)")
    if periods:
        print(f"  periods {periods[0]['p']} to {periods[-1]['p']}")

    if not apply:
        print("\nNothing removed. Re-run with --apply to remove it:")
        print("    python scripts/purge_seed.py --apply")
        return 0

    with db.write() as conn:
        conn.execute(
            f"DELETE FROM copilot_user_activity WHERE run_id IN ({placeholders})",
            ids)
        conn.execute(
            f"DELETE FROM collection_run WHERE id IN ({placeholders})", ids)

    print(f"\nRemoved {rows['c']} synthetic row(s).")
    print(aggregation.rebuild(db))
    remaining = db.query_one(
        "SELECT COUNT(*) AS c FROM copilot_user_activity")["c"]
    print(f"{remaining} collected row(s) remain.")
    return 0


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv))
