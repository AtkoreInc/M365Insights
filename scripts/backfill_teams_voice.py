"""Load Teams Voice call history once, after CallRecords.Read.All is granted.

    python scripts/backfill_teams_voice.py              # 90 days PSTN, 30 days call records
    python scripts/backfill_teams_voice.py --pstn-days 30 --record-days 7

The daily job only re-looks the last few days. Run this once so the usage,
unused-licence and quality reports start with history rather than filling up
day by day. Safe to re-run: each day replaces itself.

Microsoft keeps call records (quality, queue volume) for about 30 days, so
anything older is not available. PSTN call logs go back further; the unused
licence report needs VOICE_UNUSED_DAYS (default 90) of them.

Call records cost one Graph request per call. A busy day can take several
minutes; the script prints progress per day.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from m365insights.app import _build_collection_identity  # noqa: E402
from m365insights.config import Config  # noqa: E402
from m365insights.modules.teams_voice import calls  # noqa: E402
from m365insights.platform.graph.client import GraphClient  # noqa: E402
from m365insights.platform.graph.collector import CollectorService  # noqa: E402
from m365insights.platform.storage.db import Database  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pstn-days", type=int, default=90)
    parser.add_argument("--record-days", type=int, default=30)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(asctime)s %(levelname)-7s %(message)s")
    config = Config()
    if not config.collection_configured:
        print("Graph collection is not configured. Set TENANT_ID, "
              "COLLECTION_CLIENT_ID and a credential in .env")
        return 1

    db = Database(config.resolved_database_path)
    applied = db.migrate()
    if applied:
        print(f"Applied migration(s): {', '.join(applied)}")
    identity = _build_collection_identity(config)
    service = CollectorService(
        db, lambda version: GraphClient(identity.token, version=version))

    today = date.today()
    result = service.run(calls.USERS, period=today.isoformat())
    print(f"Teams Phone users: {result['rows']}")

    failures = 0
    record_days = min(30, max(0, args.record_days))
    # Queue calls and quality share each day's call records, so they run
    # day by day together: the records are read once per day, not twice.
    plan = [("pstn_calls", max(0, args.pstn_days), (calls.PSTN,)),
            ("call records", record_days, (calls.QUEUE_CALLS, calls.LEGS))]
    for label, days, definitions in plan:
        print(f"\n=== {label}: {days + 1} day(s) ===")
        for offset in range(days, -1, -1):
            period = (today - timedelta(days=offset)).isoformat()
            for definition in definitions:
                try:
                    result = service.run(definition, period=period)
                    print(f"  {period} {definition.dataset}: "
                          f"{result['rows']} row(s)")
                except Exception as exc:  # noqa: BLE001
                    failures += 1
                    print(f"  {period} {definition.dataset}: FAILED - {exc}")
                    if " 403" in str(exc) or "Forbidden" in str(exc):
                        print("  Access denied: grant CallRecords.Read.All "
                              "(application) to the collection app and "
                              "consent.")
                        return 1

    print(f"\nDatabase: {config.resolved_database_path}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
