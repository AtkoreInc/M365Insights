"""Call queue collection (ADR-0003, ADR-0008).

Teams call queues are not available in Microsoft Graph. They are read with
Teams PowerShell by scripts/export_call_queues.ps1, which writes a JSON file.
These collectors read that file - the portal never runs PowerShell.

What the portal adds is the part that matters: every queue member is checked
against the directory *at collection time*. The export says who is assigned;
Graph says whether that person still works here. A queue member whose account
is disabled or deleted is a departed user still taking (or rather, missing)
calls - the problem this module exists to surface.

Two collectors, one per table, both keyed by the export date so each weekly
export becomes its own period:

  * cq_queue - queue settings (routing, overflow, timeout, resource account)
  * cq_agent - one row per member, with directory status
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from m365insights.platform.graph.collector import CollectorDefinition

log = logging.getLogger(__name__)

APP_ROOT = Path(__file__).resolve().parents[3]

QUEUE_TABLE = "cq_queue"
AGENT_TABLE = "cq_agent"

QUEUE_COLUMNS = (
    "reporting_period", "collected_utc", "run_id", "export_utc", "queue_id",
    "name", "queue_type", "routing_method", "agent_alert_time",
    "overflow_threshold", "overflow_action", "overflow_target",
    "timeout_threshold", "timeout_action", "timeout_target",
    "resource_accounts", "phone_numbers", "resource_count",
    "resource_account_ids",
)
AGENT_COLUMNS = (
    "reporting_period", "collected_utc", "run_id", "queue_id", "queue_name",
    "object_id", "kind", "assigned_via", "opt_in", "display_name",
    "user_principal_name", "job_title", "department", "status",
    "status_detail",
)

ACTIVE, DISABLED, DELETED, UNKNOWN = "Active", "Disabled", "Deleted", "Unknown"
DEPARTED = (DISABLED, DELETED)

_USER_SELECT = ("displayName,userPrincipalName,accountEnabled,jobTitle,"
                "department")


class ExportMissing(FileNotFoundError):
    """No export file yet. A skip, not a failed collection."""


def export_path() -> Path:
    """Where the PowerShell export is read from.

    CALL_QUEUE_EXPORT_PATH, absolute or relative to the app folder. The
    export script resolves the same setting the same way, so the two agree as
    long as they read the same .env.
    """
    configured = os.environ.get("CALL_QUEUE_EXPORT_PATH", "").strip().strip('"')
    path = Path(configured or "data/call_queues.json")
    return path if path.is_absolute() else APP_ROOT / path


def skip_reason() -> str | None:
    """Why collection should be skipped rather than attempted, if it should.

    Until the export script has run once there is nothing to collect. That is
    an expected state, not a failure, and must not leave a failed run in the
    collection history every day. Both the daily job and collect_now.py ask
    this first.
    """
    path = export_path()
    if not path.exists():
        return (f"no call queue export at {path} - run "
                "scripts\\export_call_queues.ps1 first")
    return None


def read_export(path: Path | None = None) -> dict[str, Any]:
    path = path or export_path()
    if not path.exists():
        raise ExportMissing(
            f"No call queue export at {path}. Run "
            "scripts/export_call_queues.ps1 first.")
    # utf-8-sig: Windows PowerShell 5.1 writes UTF-8 with a byte order mark.
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(payload, list):  # Tolerate a bare list of queues.
        payload = {"queues": payload}
    payload.setdefault("queues", [])
    # ConvertTo-Json emits a single object rather than a one-item list.
    if isinstance(payload["queues"], dict):
        payload["queues"] = [payload["queues"]]
    return payload


def _as_list(value: Any) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _as_int(value: Any) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _as_flag(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        return 1 if value.strip().lower() in ("true", "1", "yes") else 0
    return 1 if value else 0


def _export_date(payload: dict[str, Any]) -> tuple[str | None, str | None]:
    stamp = payload.get("exportedUtc")
    return (str(stamp)[:10] if stamp else None), stamp


# --- Queue settings -----------------------------------------------------

def fetch_queues(client: Any) -> dict[str, Any]:
    # The Graph client is not needed: everything here is in the export.
    return read_export()


def parse_queues(payload: dict[str, Any]) -> list[dict]:
    period, stamp = _export_date(payload)
    rows = []
    for queue in payload["queues"]:
        accounts = _as_list(queue.get("resourceAccounts"))
        names = [a.get("userPrincipalName") or a.get("displayName")
                 or a.get("objectId") for a in accounts]
        numbers = [a.get("phoneNumber") for a in accounts if a.get("phoneNumber")]
        rows.append({
            "report_refresh_date": period,
            "export_utc": stamp,
            "queue_id": queue.get("queueId") or queue.get("name"),
            "name": queue.get("name"),
            "queue_type": queue.get("queueType"),
            "routing_method": queue.get("routingMethod"),
            "agent_alert_time": _as_int(queue.get("agentAlertTime")),
            "overflow_threshold": _as_int(queue.get("overflowThreshold")),
            "overflow_action": queue.get("overflowAction"),
            "overflow_target": queue.get("overflowTarget"),
            "timeout_threshold": _as_int(queue.get("timeoutThreshold")),
            "timeout_action": queue.get("timeoutAction"),
            "timeout_target": queue.get("timeoutTarget"),
            "resource_accounts": ", ".join(n for n in names if n) or None,
            "phone_numbers": ", ".join(numbers) or None,
            "resource_count": len(accounts),
            "resource_account_ids": ", ".join(
                str(a["objectId"]) for a in accounts if a.get("objectId"))
                or None,
        })
    return rows


# --- Members and their directory status ----------------------------------

def _is_not_found(exc: Exception) -> bool:
    text = str(exc)
    return " 404" in text or "Request_ResourceNotFound" in text


def resolve_user(client: Any, object_id: str) -> dict[str, Any]:
    """Directory state of one queue member.

    Active / Disabled from accountEnabled. A 404 means the account no longer
    exists: the recycle bin is checked for its name, and it is Deleted either
    way. Anything else is Unknown rather than guessed - a permissions or
    throttling problem must never be reported as a departed user.
    """
    try:
        user = client.get_json(f"users/{object_id}?$select={_USER_SELECT}")
    except Exception as exc:  # noqa: BLE001 - classified below
        if not _is_not_found(exc):
            return {"status": UNKNOWN, "status_detail": str(exc)[:500]}
        detail = "Account no longer exists in the directory."
        name = upn = None
        try:
            deleted = client.get_json(
                f"directory/deletedItems/{object_id}"
                f"?$select=displayName,userPrincipalName")
            name = deleted.get("displayName")
            upn = deleted.get("userPrincipalName")
            detail = "Account deleted - still in the recycle bin."
        except Exception:  # noqa: BLE001 - purged, or not readable
            pass
        return {"status": DELETED, "status_detail": detail,
                "display_name": name, "user_principal_name": upn}

    enabled = user.get("accountEnabled")
    status = DISABLED if enabled is False else ACTIVE
    return {
        "status": status,
        "status_detail": "Sign-in blocked (account disabled)."
                         if status == DISABLED else None,
        "display_name": user.get("displayName"),
        "user_principal_name": user.get("userPrincipalName"),
        "job_title": user.get("jobTitle"),
        "department": user.get("department"),
    }


def resolve_group(client: Any, object_id: str) -> dict[str, Any]:
    try:
        group = client.get_json(f"groups/{object_id}?$select=displayName,mail")
    except Exception as exc:  # noqa: BLE001
        if _is_not_found(exc):
            return {"status": DELETED,
                    "status_detail": "Group no longer exists."}
        return {"status": UNKNOWN, "status_detail": str(exc)[:500]}
    return {"status": ACTIVE, "display_name": group.get("displayName"),
            "user_principal_name": group.get("mail")}


def fetch_agents(client: Any) -> dict[str, Any]:
    """Read the export and attach each member's directory state.

    Results are cached by object id: the same person often sits in several
    queues, and one lookup each keeps the run short and below throttling.
    """
    payload = read_export()
    cache: dict[str, dict[str, Any]] = {}
    for queue in payload["queues"]:
        for agent in _as_list(queue.get("agents")):
            object_id = str(agent.get("objectId") or "")
            kind = agent.get("kind") or "User"
            if not object_id:
                continue
            if object_id not in cache:
                if kind == "User":
                    cache[object_id] = resolve_user(client, object_id)
                elif kind == "Group":
                    cache[object_id] = resolve_group(client, object_id)
                else:
                    # A Teams channel id is not a directory object.
                    cache[object_id] = {"status": ACTIVE,
                                        "display_name": "Teams channel"}
            agent["_directory"] = cache[object_id]
    log.info("Checked %s distinct call queue member(s)", len(cache))
    return payload


def parse_agents(payload: dict[str, Any]) -> list[dict]:
    period, _ = _export_date(payload)
    rows = []
    for queue in payload["queues"]:
        queue_id = queue.get("queueId") or queue.get("name")
        for agent in _as_list(queue.get("agents")):
            object_id = agent.get("objectId")
            if not object_id:
                continue
            found = agent.get("_directory") or {"status": UNKNOWN}
            rows.append({
                "report_refresh_date": period,
                "queue_id": queue_id,
                "queue_name": queue.get("name"),
                "object_id": str(object_id),
                "kind": agent.get("kind") or "User",
                "assigned_via": agent.get("assignedVia"),
                "opt_in": _as_flag(agent.get("optIn")),
                "display_name": found.get("display_name"),
                "user_principal_name": found.get("user_principal_name"),
                "job_title": found.get("job_title"),
                "department": found.get("department"),
                "status": found.get("status") or UNKNOWN,
                "status_detail": found.get("status_detail"),
            })
    return rows


QUEUES = CollectorDefinition(
    module="teams_voice",
    dataset="call_queues",
    graph_endpoint="Teams PowerShell Get-CsCallQueue (export file)",
    graph_version="v1.0",
    # Read from the export file. Organization.Read.All is the permission the
    # export script needs when it runs unattended as the collection app.
    permissions=("Organization.Read.All",),
    period="current",
    schedule="daily",
    key_fields=("reporting_period", "queue_id"),
    retention="configuration",
    table=QUEUE_TABLE,
    columns=QUEUE_COLUMNS,
    parser=parse_queues,
    fetcher=fetch_queues,
    relook_days=0,
)

AGENTS = CollectorDefinition(
    module="teams_voice",
    dataset="call_queue_agents",
    graph_endpoint="users/{id}, directory/deletedItems/{id}, groups/{id}",
    graph_version="v1.0",
    permissions=("User.Read.All", "Group.Read.All"),
    period="current",
    schedule="daily",
    key_fields=("reporting_period", "queue_id", "object_id"),
    retention="configuration",
    table=AGENT_TABLE,
    columns=AGENT_COLUMNS,
    parser=parse_agents,
    fetcher=fetch_agents,
    relook_days=0,
)

# --- Phone numbers (ADR-0009) ---------------------------------------------

NUMBER_TABLE = "vc_number"
NUMBER_COLUMNS = (
    "reporting_period", "collected_utc", "run_id", "number", "number_type",
    "activation_state", "assignment_status", "capability", "city", "country",
    "assigned_to_id", "assigned_to_kind", "display_name",
    "user_principal_name", "status", "status_detail",
)

RESOURCE_ACCOUNT = "Resource account"


def _number_kind(record: dict[str, Any]) -> str | None:
    """User, Resource account, Conference bridge, or None when unassigned."""
    status = str(record.get("assignmentStatus") or "").lower()
    if not record.get("assignedTo") or status in ("", "unassigned"):
        return None
    if "voiceapp" in status or "voice application" in status:
        return RESOURCE_ACCOUNT
    if "conference" in status:
        return "Conference bridge"
    return "User"


def fetch_numbers(client: Any) -> dict[str, Any]:
    """Read the numbers from the export and check each assigned user.

    Resource accounts are disabled accounts by design, so their sign-in state
    means nothing; they are only checked for existence.
    """
    payload = read_export()
    numbers = payload.get("phoneNumbers")
    if isinstance(numbers, dict):
        numbers = [numbers]
    payload["phoneNumbers"] = numbers or []
    cache: dict[str, dict[str, Any]] = {}
    for record in payload["phoneNumbers"]:
        kind = _number_kind(record)
        object_id = str(record.get("assignedTo") or "")
        if kind not in ("User", RESOURCE_ACCOUNT) or not object_id:
            continue
        if object_id not in cache:
            found = resolve_user(client, object_id)
            if kind == RESOURCE_ACCOUNT and found["status"] in (ACTIVE, DISABLED):
                found = {**found, "status": ACTIVE, "status_detail": None}
            cache[object_id] = found
        record["_directory"] = cache[object_id]
    return payload


def parse_numbers(payload: dict[str, Any]) -> list[dict]:
    period, _ = _export_date(payload)
    rows = []
    for record in payload.get("phoneNumbers") or []:
        number = record.get("number")
        if not number:
            continue
        kind = _number_kind(record)
        found = record.get("_directory") or {}
        capability = record.get("capability")
        if isinstance(capability, list):
            capability = ", ".join(str(c) for c in capability)
        rows.append({
            "report_refresh_date": period,
            "number": str(number),
            "number_type": record.get("numberType"),
            "activation_state": record.get("activationState"),
            "assignment_status": record.get("assignmentStatus"),
            "capability": capability,
            "city": record.get("city"),
            "country": record.get("country"),
            "assigned_to_id": record.get("assignedTo"),
            "assigned_to_kind": kind,
            "display_name": found.get("display_name"),
            "user_principal_name": found.get("user_principal_name"),
            "status": (found.get("status") if kind in ("User", RESOURCE_ACCOUNT)
                       else None),
            "status_detail": found.get("status_detail"),
        })
    return rows


NUMBERS = CollectorDefinition(
    module="teams_voice",
    dataset="phone_numbers",
    graph_endpoint="Teams PowerShell Get-CsPhoneNumberAssignment (export "
                   "file), users/{id}",
    graph_version="v1.0",
    permissions=("User.Read.All",),
    period="current",
    schedule="daily",
    key_fields=("reporting_period", "number"),
    retention="configuration",
    table=NUMBER_TABLE,
    columns=NUMBER_COLUMNS,
    parser=parse_numbers,
    fetcher=fetch_numbers,
    relook_days=0,
)

DEFINITIONS = (QUEUES, AGENTS, NUMBERS)
