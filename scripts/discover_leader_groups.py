"""Show the leadership groups the portal can see, and their membership.

Run this before the first collection to confirm the naming convention matches
and the collection app can read the groups:

    python scripts/discover_leader_groups.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from m365insights.app import _build_collection_identity  # noqa: E402
from m365insights.config import Config  # noqa: E402
from m365insights.modules.leadership import groups  # noqa: E402
from m365insights.platform.graph.client import GraphClient  # noqa: E402


def main() -> int:
    config = Config()
    if not config.collection_configured:
        print("Graph collection is not configured. Set TENANT_ID, "
              "COLLECTION_CLIENT_ID and a credential in .env")
        return 1

    identity = _build_collection_identity(config)
    client = GraphClient(identity.token, version="v1.0")

    print(f"Matching groups whose name ends with: "
          f"{groups.GROUP_FILTER_SUFFIX!r}\n")

    try:
        payload = groups.fetch(client)
    except Exception as exc:
        message = str(exc)
        print(f"Could not read groups: {message}\n")
        if "Request_UnsupportedQuery" in message:
            print("Graph rejected the query rather than the credential. This is "
                  "an advanced-query header problem, not a permission problem.")
        elif "403" in message or "Authorization" in message:
            print("Check that Group.Read.All is granted to the collection app "
                  "as an APPLICATION permission and admin-consented.")
        return 1

    found = payload.get("groups", [])
    if not found:
        print("No groups matched.")
        print("\nThe filter is a suffix match on displayName. If the naming "
              "convention differs, set ORG_GROUP_SUFFIX and ORG_GROUP_PATTERN "
              "in .env.")
        return 1

    print(f"{len(found)} leadership group(s):\n")
    total = 0
    for group in sorted(found, key=lambda g: -len(g.get("members", []))):
        count = len(group.get("members", []))
        total += count
        kind = "dynamic" if group.get("isDynamic") else "STATIC"
        print(f"  {count:>5} members  [{kind:>7}]  {group['displayName']}")
        print(f"                            leader parsed as: {group['leader']!r}")

    rows = groups.parse(payload)
    distinct = len(rows)
    resolved = sum(1 for r in rows if r["leader_resolution"] == "ok")

    print(f"\n  {total} memberships across {distinct} distinct people")
    print(f"  {resolved} have an immediate leader "
          f"({resolved / distinct * 100:.1f}%)" if distinct else "")

    unresolved = [r for r in rows if r["leader_resolution"] != "ok"]
    if unresolved:
        print(f"\n  {len(unresolved)} without an immediate leader "
              f"(expected for the top of the chain):")
        for row in unresolved[:10]:
            print(f"    - {row['display_name']} ({row['user_principal_name']})")

    print("\nIf this looks right, collect it with:")
    print("  python scripts/collect_now.py leadership")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
