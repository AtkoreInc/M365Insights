"""Run a Copilot Adoption collection immediately.

Collects from Microsoft Graph and rebuilds the trend tables, without waiting
for the scheduler. Use after configuring the collection identity:

    python scripts/collect_now.py           # default re-look window
    python scripts/collect_now.py 2026-08-24  # one specific period
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from m365insights.app import _build_collection_identity  # noqa: E402
from m365insights.config import Config  # noqa: E402
from m365insights.modules.copilot_adoption import aggregation  # noqa: E402
from m365insights.modules.copilot_adoption.collector import DEFINITION  # noqa: E402
from m365insights.platform.graph.client import GraphClient  # noqa: E402
from m365insights.platform.graph.collector import CollectorService  # noqa: E402
from m365insights.platform.storage.db import Database  # noqa: E402


def main(period: str | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO, stream=sys.stdout,
        format="%(asctime)s %(levelname)-7s %(message)s")

    config = Config()
    if not config.collection_configured:
        print("Graph collection is not configured. Set TENANT_ID, "
              "COLLECTION_CLIENT_ID and a credential in .env")
        return 1

    db = Database(config.resolved_database_path)
    db.migrate()

    identity = _build_collection_identity(config)
    service = CollectorService(
        db, lambda version: GraphClient(identity.token, version=version))

    try:
        if period:
            results = [service.run(DEFINITION, period=period)]
        else:
            results = service.run_with_relook(DEFINITION)
    except Exception as exc:
        print(f"\nCollection failed: {exc}")
        print("Run 'python scripts/test_graph.py' to diagnose.")
        return 1

    total = sum(r["rows"] for r in results)
    print(f"\nCollected {total} row(s) across {len(results)} period(s)")

    if any(r.get("pseudonymized") for r in results):
        print("Note: user identifiers are concealed by tenant privacy settings.")

    print(aggregation.rebuild(db))
    print(f"Database: {config.resolved_database_path}")
    print("\nStart the portal to view the reports:  python run.py")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
