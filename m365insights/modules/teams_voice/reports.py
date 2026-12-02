"""Call queue health reports (ADR-0006, ADR-0008).

The question these answer is operational: which call queues will not be
answered, and who needs removing or adding. Every issue row says what to do and
drills to the queues or people behind it.

"Working" agent: an Active account that has not opted out of the queue. A queue
whose only members are departed or opted out rings nobody.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from m365insights.platform.auth.roles import Role
from m365insights.platform.reporting.definitions import (Column, KpiTile,
                                                         ReportDefinition)
from m365insights.platform.storage.db import Database

from .collector import ACTIVE, DEPARTED, UNKNOWN

MODULE = "teams_voice"

# The export is run by hand weekly, so allow a week plus a day of slack before
# calling it out of date.
MAX_AGE_HOURS = int(os.environ.get("CALL_QUEUE_MAX_AGE_HOURS", "192"))

NO_DATA = ("No call queue data has been collected yet. Run "
           "scripts\\export_call_queues.ps1, then collect the Teams Voice "
           "module (or wait for the daily collection).")

EMPTY = {"period": None, "rows": [], "kpis": [], "chart": None}


def _latest_period(db: Database) -> str | None:
    row = db.query_one("SELECT MAX(reporting_period) AS p FROM cq_queue")
    return row["p"] if row and row["p"] else None


def _load(db: Database, period: str) -> list[dict[str, Any]]:
    """Queues for one period, each with its members attached."""
    queues = [dict(r) for r in db.query(
        "SELECT * FROM cq_queue WHERE reporting_period = ? ORDER BY name",
        (period,))]
    members: dict[str, list[dict]] = {}
    for record in db.query(
            "SELECT * FROM cq_agent WHERE reporting_period = ?"
            " ORDER BY display_name", (period,)):
        members.setdefault(record["queue_id"], []).append(dict(record))
    for queue in queues:
        agents = members.get(queue["queue_id"], [])
        users = [a for a in agents if a["kind"] == "User"]
        queue["agents"] = agents
        queue["users"] = users
        queue["containers"] = [a for a in agents if a["kind"] != "User"]
        queue["working"] = [a for a in users if a["status"] == ACTIVE
                            and a["opt_in"] != 0]
        queue["departed"] = [a for a in users if a["status"] in DEPARTED]
        queue["unknown"] = [a for a in users if a["status"] == UNKNOWN]
        queue["opted_out"] = [a for a in users if a["status"] == ACTIVE
                              and a["opt_in"] == 0]
    return queues


def _export_age_hours(queues: list[dict]) -> float | None:
    stamps = [q["export_utc"] for q in queues if q.get("export_utc")]
    if not stamps:
        return None
    try:
        exported = datetime.fromisoformat(max(stamps).replace("Z", "+00:00"))
    except ValueError:
        return None
    if exported.tzinfo is None:
        exported = exported.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - exported).total_seconds() / 3600


def _rings_nobody(queue: dict) -> bool:
    """Has users, none can take a call - and that is known, not a failed
    lookup. Members whose status could not be checked are reported separately
    rather than as departed."""
    users = queue["users"]
    return (bool(users) and not queue["working"]
            and len(queue["unknown"]) < len(users))


def _state(queue: dict) -> str:
    """One-word health for the queue list."""
    if not queue["agents"]:
        return "Empty"
    if _rings_nobody(queue):
        return "Nobody working"
    if not queue["users"]:
        return "Group has no members"
    if queue["departed"]:
        return "Departed users"
    if queue["resource_count"] == 0:
        return "No resource account"
    if len(queue["working"]) == 1:
        return "Single agent"
    if queue["unknown"]:
        return "Agents unchecked"
    return "OK"


# Issue codes, in the order they are shown: queues that ring nobody first.
ISSUES = {
    "empty": (
        "Call queue has no agents",
        "Nobody is assigned, so calls are never answered. Assign users or a "
        "group, or retire the queue and its resource account."),
    "nobody": (
        "Every agent has left or opted out",
        "The queue still has members, but none can take a call. Remove the "
        "departed users and assign current staff."),
    "group_only": (
        "Group or channel assigned, but no members found",
        "Check the assigned group or team channel still has members. If the "
        "group is empty the queue rings nobody."),
    "departed": (
        "Departed users still assigned",
        "Remove these people from the queue. Disabled or deleted accounts "
        "cannot answer calls."),
    "single": (
        "Only one working agent",
        "One absence leaves the queue unanswered. Add a backup agent."),
    "no_ra": (
        "No resource account",
        "Without a resource account the queue cannot be called or reached "
        "from an auto attendant. Assign one, or retire the queue."),
    "unknown": (
        "Agents that could not be checked",
        "The directory lookup failed for these accounts. Usually temporary - "
        "re-run collection. If it persists, check the collection app's "
        "permissions."),
}


def _matches(code: str, queue: dict) -> bool:
    if code == "empty":
        return not queue["agents"]
    if code == "nobody":
        return _rings_nobody(queue)
    if code == "group_only":
        return bool(queue["containers"]) and not queue["users"]
    if code == "departed":
        return bool(queue["departed"])
    if code == "single":
        return len(queue["working"]) == 1
    if code == "no_ra":
        return queue["resource_count"] == 0
    if code == "unknown":
        return bool(queue["unknown"])
    return False


INCOMPLETE = ("The latest call queue export has no agents or resource "
              "accounts for any queue, which means the queue details were not "
              "exported rather than that every queue is empty. Re-run "
              "scripts\\export_call_queues.ps1 (v27 or later), then collect "
              "the Teams Voice module again.")


def _incomplete(queues: list[dict]) -> bool:
    """Every queue bare: an export that returned names only (v26's
    -ExcludeContent bug), not a tenant where every queue is unstaffed."""
    return bool(queues) and not any(q["agents"] or q["resource_count"]
                                    for q in queues)


def load_health(db: Database, period: str | None = None) -> dict[str, Any]:
    target = period or _latest_period(db)
    if not target:
        return {**EMPTY, "explanation": NO_DATA}
    queues = _load(db, target)
    if _incomplete(queues):
        return {**EMPTY, "period": target, "explanation": INCOMPLETE}

    issues = []
    for code, (title, action) in ISSUES.items():
        hit = [q for q in queues if _matches(code, q)]
        if not hit:
            continue
        if code == "departed":
            people = sum(len(q["departed"]) for q in hit)
        elif code == "unknown":
            people = sum(len(q["unknown"]) for q in hit)
        else:
            people = None
        issues.append({"issue": title, "detail": action, "queues": len(hit),
                       "people": people, "state_code": code})

    age = _export_age_hours(queues)
    explanation = None
    if age is not None and age > MAX_AGE_HOURS:
        days = round(age / 24)
        explanation = (f"The call queue export is {days} days old. Queue "
                       "assignments may have changed since - run "
                       "scripts\\export_call_queues.ps1 again. People's "
                       "account status is current as of the last collection.")
        issues.append({
            "issue": f"Call queue export is {days} days old",
            "detail": "Re-run the export so changes to queue membership are "
                      "picked up.",
            "queues": None, "people": None, "state_code": None})

    if not issues:
        issues.append({"issue": "No issues found",
                       "detail": "Every queue has at least two working agents "
                                 "and a resource account.",
                       "queues": 0, "people": None, "state_code": None})

    needing = sum(1 for q in queues if _state(q) != "OK")
    departed = {a["object_id"] for q in queues for a in q["departed"]}
    exported = max((q["export_utc"] or "" for q in queues), default="")[:10]
    kpis = [
        {"key": "queues", "label": "Call Queues", "value": len(queues),
         "delta": None},
        {"key": "attention", "label": "Queues Needing Attention",
         "value": needing, "delta": None},
        {"key": "departed", "label": "Departed Users Assigned",
         "value": len(departed), "delta": None},
        {"key": "exported", "label": "Queue Data Exported",
         "value": exported or "n/a", "delta": None},
    ]
    return {"period": target, "rows": issues, "kpis": kpis, "chart": None,
            "explanation": explanation}


def _summary(values: list[str | None]) -> str:
    counts: dict[str, int] = {}
    for value in values:
        key = value or "Unknown"
        counts[key] = counts.get(key, 0) + 1
    return ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "—"


def _action(action: str | None, threshold: Any, unit: str,
            target: str | None) -> str:
    if not action:
        return "—"
    text = f"{action} after {threshold} {unit}" if threshold is not None else action
    return f"{text} → {target}" if target else text


def load_queues(db: Database, period: str | None = None) -> dict[str, Any]:
    target = period or _latest_period(db)
    if not target:
        return {**EMPTY, "explanation": NO_DATA}
    queues = _load(db, target)
    if _incomplete(queues):
        return {**EMPTY, "period": target, "explanation": INCOMPLETE}
    rows = []
    for queue in queues:
        rows.append({
            "name": queue["name"] or queue["queue_id"],
            "queue_code": f"q:{queue['queue_id']}",
            "health": _state(queue),
            "routing": queue["routing_method"] or "—",
            "assigned": len(queue["users"]),
            "working": len(queue["working"]),
            "departed": len(queue["departed"]),
            "assigned_via": _summary([a["assigned_via"]
                                      for a in queue["agents"]]),
            "resource_account": queue["resource_accounts"] or "None",
            "phone_number": queue["phone_numbers"] or "—",
            "overflow": _action(queue["overflow_action"],
                                queue["overflow_threshold"], "calls",
                                queue["overflow_target"]),
            "timeout": _action(queue["timeout_action"],
                               queue["timeout_threshold"], "sec",
                               queue["timeout_target"]),
        })
    # Problems first, then alphabetical.
    rows.sort(key=lambda r: (r["health"] == "OK", r["name"].lower()))
    kpis = [
        {"key": "queues", "label": "Call Queues", "value": len(rows),
         "delta": None},
        {"key": "agents", "label": "Agent Assignments",
         "value": sum(r["assigned"] for r in rows), "delta": None},
        {"key": "working", "label": "Working Assignments",
         "value": sum(r["working"] for r in rows), "delta": None},
    ]
    return {"period": target, "rows": rows, "kpis": kpis, "chart": None}


def _note(agent: dict) -> str:
    if agent["status"] == ACTIVE and agent["opt_in"] == 0:
        return "Opted out - not taking calls"
    detail = agent.get("status_detail") or ""
    if (agent["kind"] == "User" and agent["status"] in DEPARTED
            and agent["assigned_via"] in ("Group", "Channel")):
        # Removing them from the queue would not stick: they arrive through
        # the group, so it is the group membership that needs correcting.
        where = "team" if agent["assigned_via"] == "Channel" else "group"
        detail = f"{detail} Remove from the assigned {where}.".strip()
    return detail


def _member_row(queue: dict, agent: dict | None, note: str = "") -> dict:
    if agent is None:
        return {"queue": queue["name"], "member": "—", "user": "—",
                "status": "—", "assigned_via": "—", "note": note}
    kind = agent["kind"]
    name = agent["display_name"] or ("(unknown account)" if kind == "User"
                                     else f"(unknown {kind.lower()})")
    if kind != "User":
        name = f"{name} [{kind}]"
    return {"queue": queue["name"], "member": name,
            "user": agent["user_principal_name"] or agent["object_id"],
            "status": agent["status"],
            "assigned_via": agent["assigned_via"] or "—",
            "note": _note(agent)}


def load_detail(db: Database, period: str | None = None,
                leader: str | None = None) -> dict[str, Any]:
    """The queues or people behind one issue, or the members of one queue.

    The selection arrives in the platform's drill-down parameter, which is
    named `leader` for historical reasons.
    """
    target = period or _latest_period(db)
    if not target or not leader:
        return {**EMPTY, "period": target}
    queues = _load(db, target)
    rows: list[dict] = []
    explanation = None

    if leader.startswith("q:"):
        queue_id = leader[2:]
        for queue in queues:
            if queue["queue_id"] != queue_id:
                continue
            explanation = (f"Members of {queue['name']}. Health: "
                           f"{_state(queue)}.")
            rows = [_member_row(queue, a) for a in queue["agents"]]
            if not rows:
                rows = [_member_row(queue, None, "No agents assigned.")]
    elif leader in ISSUES:
        title, action = ISSUES[leader]
        explanation = f"{title}. {action}"
        for queue in queues:
            if not _matches(leader, queue):
                continue
            if leader == "departed":
                rows += [_member_row(queue, a) for a in queue["departed"]]
            elif leader == "unknown":
                rows += [_member_row(queue, a) for a in queue["unknown"]]
            elif leader == "nobody":
                rows += [_member_row(queue, a) for a in queue["users"]]
            elif leader == "single":
                rows += [_member_row(queue, a) for a in queue["working"]]
            elif leader == "group_only":
                rows += [_member_row(queue, a) for a in queue["containers"]]
            else:
                rows.append(_member_row(queue, None, title))

    rows.sort(key=lambda r: ((r["queue"] or "").lower(), r["member"].lower()))
    kpis = [{"key": "rows", "label": "Records", "value": len(rows),
             "delta": None}]
    return {"period": target, "rows": rows, "kpis": kpis, "chart": None,
            "explanation": explanation}


DEFINITIONS = (
    ReportDefinition(
        module=MODULE,
        key="queue_health",
        title="Call Queue Health",
        description="Call queues that will not be answered or need "
                    "attention: empty queues, departed users still assigned, "
                    "single points of failure and queues with no resource "
                    "account. Select an issue to see the queues and people.",
        visualization="table",
        loader=load_health,
        columns=(
            Column("issue", "Issue",
                   drill_to="queue_detail", drill_key="state_code"),
            Column("detail", "What To Do"),
            Column("queues", "Queues", "number"),
            Column("people", "People", "number"),
        ),
        kpis=(
            KpiTile("queues", "Call Queues"),
            KpiTile("attention", "Queues Needing Attention",
                    higher_is_better=False),
            KpiTile("departed", "Departed Users Assigned",
                    higher_is_better=False),
            KpiTile("exported", "Queue Data Exported", kind="date"),
        ),
        minimum_role=Role.VIEWER,
    ),
    ReportDefinition(
        module=MODULE,
        key="queues",
        title="Call Queues",
        description="Every call queue with its agents, routing, resource "
                    "account and overflow / timeout handling. Select a queue "
                    "to see its members.",
        visualization="table",
        loader=load_queues,
        columns=(
            Column("name", "Queue",
                   drill_to="queue_detail", drill_key="queue_code"),
            Column("health", "Health"),
            Column("routing", "Routing"),
            Column("assigned", "Agents", "number"),
            Column("working", "Working", "number"),
            Column("departed", "Departed", "number"),
            Column("assigned_via", "Assigned Via"),
            Column("resource_account", "Resource Account"),
            Column("phone_number", "Number"),
            Column("overflow", "Overflow"),
            Column("timeout", "Timeout"),
        ),
        kpis=(
            KpiTile("queues", "Call Queues"),
            KpiTile("agents", "Agent Assignments"),
            KpiTile("working", "Working Assignments"),
        ),
        minimum_role=Role.VIEWER,
    ),
    ReportDefinition(
        module=MODULE,
        key="queue_detail",
        title="Call Queue Detail",
        description="The queues or people behind one call queue issue, or the "
                    "members of one queue.",
        visualization="table",
        loader=load_detail,
        columns=(
            Column("queue", "Queue"),
            Column("member", "Agent"),
            Column("user", "User"),
            Column("status", "Status"),
            Column("assigned_via", "Assigned Via"),
            Column("note", "Note"),
        ),
        minimum_role=Role.VIEWER,
        hidden=True,
    ),
)
