"""Show the raw Copilot report exactly as Microsoft returns it.

Use when collection returns no rows, to see what the tenant actually sent.

    python scripts/show_raw.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from m365insights.app import _build_collection_identity  # noqa: E402
from m365insights.config import Config  # noqa: E402
from m365insights.modules.copilot_adoption.collector import DEFINITION  # noqa: E402
from m365insights.platform.graph.client import GraphClient  # noqa: E402


def main() -> int:
    config = Config()
    if not config.collection_configured:
        print("Graph collection is not configured. See .env")
        return 1

    identity = _build_collection_identity(config)
    client = GraphClient(identity.token, version=DEFINITION.graph_version)

    print(f"GET {DEFINITION.graph_version}/{DEFINITION.graph_endpoint}")
    print("=" * 70)

    raw = client.get_report_csv(DEFINITION.graph_endpoint)
    text = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
    lines = text.splitlines()

    print(f"{len(text)} characters, {len(lines)} line(s)\n")

    if not lines:
        print("(the response body was completely empty)")
        return 0

    # Header, then a few data rows. Nothing beyond that, to limit how much
    # user-identifying data is printed to a console.
    print("HEADER:")
    print(f"  {lines[0]}\n")

    if len(lines) == 1:
        print("No data rows - the tenant returned column names only.")
        return 0

    shown = min(3, len(lines) - 1)
    print(f"FIRST {shown} DATA ROW(S):")
    for row in lines[1:1 + shown]:
        print(f"  {row}")

    if len(lines) - 1 > shown:
        print(f"\n... and {len(lines) - 1 - shown} more row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
