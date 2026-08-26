"""Dump the full HTTP exchange for the Copilot report request.

Shows status, headers, content type, encoding and the raw beginning of the
body, so a malformed read can be told apart from a genuinely empty report.

    python scripts/dump_response.py
"""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests  # noqa: E402

from m365insights.app import _build_collection_identity  # noqa: E402
from m365insights.config import Config  # noqa: E402

GRAPH = "https://graph.microsoft.com"

TARGETS = [
    ("beta", "reports/getMicrosoft365CopilotUsageUserDetail(period='D7')"),
    ("v1.0", "reports/getMicrosoft365CopilotUsageUserDetail(period='D7')"),
    ("v1.0", "reports/getOffice365ActiveUserDetail(period='D7')"),
]


def dump(token: str, version: str, endpoint: str) -> None:
    url = f"{GRAPH}/{version}/{endpoint}"
    print("=" * 78)
    print(f"GET {version}/{endpoint}")
    print("=" * 78)

    session = requests.Session()
    response = session.get(
        url, headers={"Authorization": f"Bearer {token}"},
        timeout=120, allow_redirects=True)

    print(f"status           : {response.status_code}")
    print(f"final url        : {response.url[:120]}")
    print(f"redirects        : {len(response.history)}")
    print(f"content-type     : {response.headers.get('Content-Type')}")
    print(f"content-encoding : {response.headers.get('Content-Encoding')}")
    print(f"content-length   : {response.headers.get('Content-Length')}")
    print(f"apparent encoding: {response.encoding}")
    print(f"raw bytes        : {len(response.content)}")

    body = response.text
    lines = body.splitlines()
    print(f"decoded chars    : {len(body)}")
    print(f"line count       : {len(lines)}")
    print()
    print("FIRST 600 CHARACTERS OF BODY:")
    print("-" * 78)
    print(body[:600] if body else "(empty)")
    print("-" * 78)

    if response.status_code >= 400:
        print("\n(this request failed - see status above)")
    print()


def main() -> int:
    config = Config()
    if not config.collection_configured:
        print("Graph collection is not configured. See .env")
        return 1

    identity = _build_collection_identity(config)
    token = identity.token()

    for version, endpoint in TARGETS:
        try:
            dump(token, version, endpoint)
        except Exception as exc:
            print(f"request raised: {exc}\n")

    print("The third request is a standard Office 365 usage report. If that")
    print("one returns data and the Copilot ones do not, the problem is")
    print("specific to Copilot reporting rather than to reporting generally.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
