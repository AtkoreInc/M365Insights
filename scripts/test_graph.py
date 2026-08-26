"""Test the Microsoft Graph connection.

Checks the collection identity end to end and reports, in plain language,
exactly which step failed. Run before the first real collection:

    python scripts/test_graph.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from m365insights.config import Config  # noqa: E402

LOGIN = "https://login.microsoftonline.com"
GRAPH = "https://graph.microsoft.com"


def line(text: str = "") -> None:
    print(text, flush=True)


def check_config(config: Config) -> bool:
    line("1. Configuration")
    missing = []
    if not config.tenant_id:
        missing.append("TENANT_ID")
    if not config.collection_client_id:
        missing.append("COLLECTION_CLIENT_ID")
    if not (config.collection_cert_path or config.collection_client_secret):
        missing.append("COLLECTION_CLIENT_SECRET (or COLLECTION_CERT_PATH)")

    if missing:
        line(f"   FAILED - not set in .env: {', '.join(missing)}")
        return False

    line(f"   Tenant:    {config.tenant_id}")
    line(f"   Client:    {config.collection_client_id}")
    credential = "certificate" if config.collection_cert_path else "client secret"
    line(f"   Credential: {credential}")
    line("   OK")
    return True


def check_network() -> bool:
    line()
    line("2. Network access")
    import requests

    ok = True
    for name, url in (("login.microsoftonline.com", LOGIN),
                      ("graph.microsoft.com", GRAPH)):
        try:
            requests.get(url, timeout=20)
            line(f"   {name}: reachable")
        except Exception as exc:
            line(f"   {name}: UNREACHABLE - {exc}")
            ok = False
    if not ok:
        line("   FAILED - the server cannot reach Microsoft. Check the firewall")
        line("   or proxy settings for outbound HTTPS (443).")
    return ok


def check_token(config: Config) -> str | None:
    line()
    line("3. Authentication")
    from m365insights.app import _build_collection_identity

    try:
        identity = _build_collection_identity(config)
        token = identity.token()
        line("   Token acquired")
        return token
    except Exception as exc:
        message = str(exc)
        line(f"   FAILED - {message}")
        if "AADSTS7000215" in message or "invalid_client" in message:
            line("   The client secret is wrong or expired. Create a new one")
            line("   under Certificates & secrets and copy the Value column.")
        elif "AADSTS700016" in message or "not found in the directory" in message:
            line("   The client ID was not found in this tenant. Check")
            line("   COLLECTION_CLIENT_ID and TENANT_ID match the app registration.")
        elif "AADSTS90002" in message:
            line("   The tenant ID was not found. Check TENANT_ID.")
        return None


def decode_roles(token: str) -> list[str]:
    """Read the roles claim without validating - this is diagnostics only."""
    import base64
    import json

    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        return claims.get("roles", [])
    except Exception:
        return []


def check_permissions(token: str) -> bool:
    line()
    line("4. Granted permissions")
    roles = decode_roles(token)
    if not roles:
        line("   FAILED - the token carries no application permissions.")
        line("   Admin consent has probably not been granted. In the app")
        line("   registration, open API permissions and click")
        line("   'Grant admin consent'.")
        return False

    for role in sorted(roles):
        line(f"   {role}")

    if "Reports.Read.All" not in roles:
        line("   FAILED - Reports.Read.All is missing. Add it as an")
        line("   APPLICATION permission (not delegated), then grant consent.")
        return False
    line("   OK - Reports.Read.All present")
    return True


def check_report(config: Config) -> bool:
    line()
    line("5. Copilot usage report")
    from m365insights.app import _build_collection_identity
    from m365insights.platform.graph.client import GraphClient
    from m365insights.modules.copilot_adoption.collector import DEFINITION

    identity = _build_collection_identity(config)
    client = GraphClient(identity.token, version=DEFINITION.graph_version)

    line(f"   Endpoint: {DEFINITION.graph_version}/{DEFINITION.graph_endpoint}")
    try:
        raw = client.get_report_csv(DEFINITION.graph_endpoint)
    except Exception as exc:
        message = str(exc)
        line(f"   FAILED - {message[:300]}")
        if "404" in message:
            line()
            line("   A 404 usually means this endpoint name has changed or is")
            line("   not available in your tenant. The Copilot reporting APIs")
            line("   are still evolving. Check the current endpoint name in")
            line("   Microsoft Graph documentation and update graph_endpoint in")
            line("   m365insights/modules/copilot_adoption/collector.py")
        elif "403" in message:
            line()
            line("   A 403 means the permission was not accepted. Confirm")
            line("   Reports.Read.All is an APPLICATION permission and that")
            line("   admin consent shows a green tick.")
        return False

    text = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    line(f"   Response: {len(text)} characters, {len(lines)} lines")

    if not lines:
        line("   FAILED - the report returned no content at all.")
        line("   The endpoint responded, but the body was empty.")
        return False

    if len(lines) == 1:
        line(f"   Header: {lines[0][:200]}")
        line()
        line("   FAILED - the report has a header row but no data rows.")
        line("   The connection works; the tenant returned no users.")
        line("   Most likely causes:")
        line("     - no Microsoft 365 Copilot licences are assigned")
        line("     - usage data has not yet been published for this period")
        line("       (Microsoft publishes on a lag of a few days)")
        line("   Check the Copilot usage report in the Microsoft 365 admin")
        line("   centre. If it shows users there, tell your developer the")
        line("   header line above - the column names may have changed.")
        return False

    line(f"   Header: {lines[0][:160]}")

    from m365insights.modules.copilot_adoption.collector import parse
    rows = parse(text)
    line(f"   Parsed {len(rows)} user row(s)")

    if not rows:
        line()
        line("   FAILED - the report contained data lines but none could be")
        line("   read. The column names have probably changed.")
        line("   Send your developer this header line so the mapping can be")
        line("   corrected:")
        line(f"     {lines[0][:400]}")
        return False

    if rows:
        active = sum(1 for r in rows if r["is_active"])
        line(f"   {active} of {len(rows)} show Copilot activity")
        sample = rows[0].get("user_principal_name") or ""
        if sample and "@" not in sample:
            line()
            line("   NOTE - user identifiers appear to be concealed by your")
            line("   tenant's report privacy setting. Reports will show")
            line("   pseudonymised users. This is a tenant setting, not a fault.")
    line("   OK")
    return True


def main() -> int:
    line("Microsoft Graph connection test")
    line("=" * 50)
    config = Config()

    if not check_config(config):
        return 1
    if not check_network():
        return 1

    token = check_token(config)
    if not token:
        return 1
    if not check_permissions(token):
        return 1
    if not check_report(config):
        return 1

    line()
    line("=" * 50)
    line("All checks passed. Run the first collection with:")
    line("    python scripts/collect_now.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
