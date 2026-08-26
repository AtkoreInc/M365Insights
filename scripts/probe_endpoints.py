"""Probe Copilot report endpoint variants to find one that returns data.

The Copilot reporting APIs are still changing, and a variant that responds
with column names but no rows looks like "no data" when it may simply be the
wrong variant. This tries the known forms and reports which return rows.

    python scripts/probe_endpoints.py
"""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from m365insights.app import _build_collection_identity  # noqa: E402
from m365insights.config import Config  # noqa: E402
from m365insights.platform.graph.client import GraphClient  # noqa: E402

# Microsoft publishes usage data on a lag, so probe dates a few days back.
D3 = (date.today() - timedelta(days=3)).isoformat()
D5 = (date.today() - timedelta(days=5)).isoformat()

VARIANTS = [
    ("v1.0", "reports/getMicrosoft365CopilotUsageUserDetail(period='D7')"),
    ("v1.0", "reports/getMicrosoft365CopilotUsageUserDetail(period='D30')"),
    ("beta", "reports/getMicrosoft365CopilotUsageUserDetail(period='D30')"),
    ("beta", "reports/getMicrosoft365CopilotUsageUserDetail(period='D90')"),
    ("v1.0", f"reports/getMicrosoft365CopilotUsageUserDetail(date={D3})"),
    ("beta", f"reports/getMicrosoft365CopilotUsageUserDetail(date={D3})"),
    ("v1.0", f"reports/getMicrosoft365CopilotUsageUserDetail(date={D5})"),
    ("beta", "reports/getMicrosoft365CopilotUserCountSummary(period='D30')"),
    ("beta", "reports/getMicrosoft365CopilotUsageUserSummary(period='D30')"),
]


def probe(config: Config, version: str, endpoint: str) -> tuple[str, int, str]:
    """Returns (outcome, data_row_count, header_or_error)."""
    identity = _build_collection_identity(config)
    client = GraphClient(identity.token, version=version)
    try:
        raw = client.get_report_csv(endpoint)
    except Exception as exc:
        message = str(exc)
        if "404" in message:
            return "not found", 0, ""
        if "403" in message:
            return "forbidden", 0, ""
        return "error", 0, message[:120]

    text = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return "empty body", 0, ""
    if len(lines) == 1:
        return "header only", 0, lines[0][:300]
    return "HAS DATA", len(lines) - 1, lines[0][:300]


def main() -> int:
    config = Config()
    if not config.collection_configured:
        print("Graph collection is not configured. See .env")
        return 1

    print("Probing Copilot report endpoints")
    print("=" * 78)

    winners = []
    for version, endpoint in VARIANTS:
        label = f"{version}  {endpoint}"
        print(f"\n{label}")
        outcome, rows, detail = probe(config, version, endpoint)
        if outcome == "HAS DATA":
            print(f"   >>> {outcome}: {rows} data row(s)")
            print(f"   header: {detail}")
            winners.append((version, endpoint, rows, detail))
        else:
            print(f"   {outcome}" + (f" - {detail}" if detail else ""))

    print("\n" + "=" * 78)
    if winners:
        print("Endpoints returning data:\n")
        for version, endpoint, rows, header in winners:
            print(f"  {version}  {endpoint}")
            print(f"      {rows} row(s)")
        best = winners[0]
        print("\nSend your developer the version, endpoint and header line above")
        print("so the collector can be pointed at it.")
    else:
        print("No variant returned data rows.")
        print()
        print("The admin centre showing users while every API variant returns")
        print("none usually means one of:")
        print("  - the tenant has not enabled usage reporting through the API")
        print("  - reporting data for these periods has not been published yet")
        print("  - this tenant uses a different report name")
        print()
        print("Worth checking in the Microsoft 365 admin centre:")
        print("  Settings > Org settings > Reports")
        print("and confirm reports are not restricted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
