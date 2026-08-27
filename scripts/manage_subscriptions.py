"""List and remove report subscriptions from the command line.

Useful when a subscription is unreachable from the portal - for example one
created under DEMO_MODE, whose owner (demo@localhost) is an identity nobody can
present once the portal is deployed.

    python scripts/manage_subscriptions.py list
    python scripts/manage_subscriptions.py delete 3
    python scripts/manage_subscriptions.py delete-orphans
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from m365insights.config import Config  # noqa: E402
from m365insights.platform.storage.db import Database  # noqa: E402

# Identities that cannot own a subscription in a deployed portal.
ORPHAN_OWNERS = ("demo@localhost", "")


def _db() -> Database:
    return Database(Config().resolved_database_path)


def listing() -> int:
    rows = _db().query(
        "SELECT id, report_name, recipients, cadence, owner_email, enabled"
        " FROM report_subscription ORDER BY id")
    if not rows:
        print("No subscriptions.")
        return 0
    for row in rows:
        state = "enabled" if row["enabled"] else "paused"
        orphan = " [ORPHANED OWNER]" if row["owner_email"] in ORPHAN_OWNERS else ""
        print(f"{row['id']:>4}  {row['report_name']:<40} {row['cadence']:<8} "
              f"{state:<8} -> {row['recipients']}  (owner: "
              f"{row['owner_email'] or 'none'}){orphan}")
    return 0


def delete(subscription_id: int) -> int:
    db = _db()
    row = db.query_one("SELECT report_name, recipients FROM report_subscription"
                       " WHERE id = ?", (subscription_id,))
    if not row:
        print(f"No subscription with id {subscription_id}.")
        return 1
    with db.write() as conn:
        conn.execute("DELETE FROM report_subscription WHERE id = ?",
                     (subscription_id,))
    print(f"Deleted {subscription_id}: {row['report_name']} -> {row['recipients']}")
    return 0


def delete_orphans() -> int:
    db = _db()
    placeholders = ", ".join("?" for _ in ORPHAN_OWNERS)
    rows = db.query(
        f"SELECT id, report_name, recipients FROM report_subscription"
        f" WHERE owner_email IN ({placeholders})", ORPHAN_OWNERS)
    if not rows:
        print("No orphaned subscriptions.")
        return 0
    with db.write() as conn:
        conn.execute(
            f"DELETE FROM report_subscription WHERE owner_email IN ({placeholders})",
            ORPHAN_OWNERS)
    for row in rows:
        print(f"Deleted {row['id']}: {row['report_name']} -> {row['recipients']}")
    return 0


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] == "list":
        return listing()
    if args[0] == "delete" and len(args) == 2 and args[1].isdigit():
        return delete(int(args[1]))
    if args[0] == "delete-orphans":
        return delete_orphans()
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
