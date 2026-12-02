"""Teams Voice usage, licence, number, queue volume and quality reports
(ADR-0006, ADR-0009).

Each report covers a trailing window ending on the latest day collected:
VOICE_REPORT_DAYS (default 30) for usage, volume and quality, and
VOICE_UNUSED_DAYS (default 90) for deciding a licence or number is unused.

Per-person reports are Analyst (ADR-0004); site, network, device and queue
summaries are Viewer.
"""
from __future__ import annotations

import os
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any

from m365insights.platform.auth.roles import Role
from m365insights.platform.reporting.definitions import (Column, KpiTile,
                                                         ReportDefinition)
from m365insights.platform.storage.db import Database

from .collector import DEPARTED, RESOURCE_ACCOUNT

MODULE = "teams_voice"


def _int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, "").strip() or default))
    except ValueError:
        return default


REPORT_DAYS = _int_env("VOICE_REPORT_DAYS", 30)
UNUSED_DAYS = _int_env("VOICE_UNUSED_DAYS", 90)
DEVICE_MIN_LEGS = _int_env("VOICE_DEVICE_MIN_LEGS", 10)
DETAIL_LIMIT = 1000

NO_SITE = "(No office set)"
EMPTY = {"period": None, "rows": [], "kpis": [], "chart": None}

NO_CALL_DATA = (
    "No call data has been collected yet. Teams Voice call reporting needs "
    "the CallRecords.Read.All application permission on the collection app. "
    "Once granted, run scripts\\backfill_teams_voice.py once to load history, "
    "then the daily collection keeps it current.")


# --- Shared helpers --------------------------------------------------------

def _latest(db: Database, table: str) -> str | None:
    row = db.query_one(f"SELECT MAX(reporting_period) AS p FROM {table}")
    return row["p"] if row and row["p"] else None


def _first(db: Database, table: str) -> str | None:
    row = db.query_one(f"SELECT MIN(reporting_period) AS p FROM {table}")
    return row["p"] if row and row["p"] else None


def _window(end: str, days: int) -> str:
    return (date.fromisoformat(end) - timedelta(days=days - 1)).isoformat()


def _site(value: str | None) -> str:
    return (value or "").strip() or NO_SITE


def _minutes(seconds: Any) -> float:
    return round((seconds or 0) / 60, 1)


def _when(stamp: str | None) -> str:
    return f"{stamp[:16].replace('T', ' ')} UTC" if stamp else "—"


def _pct(part: int, whole: int) -> str:
    """KPI tiles print their value as-is, so a rate is formatted here."""
    return f"{part / whole * 100:.1f}%" if whole else "n/a"


def _window_text(start: str, end: str) -> str:
    return f"{start} to {end} (UTC)"


# --- PSTN usage ---------------------------------------------------------------

def _pstn_rows(db: Database, start: str, end: str) -> list[dict]:
    return db.query(
        "SELECT * FROM vc_pstn_call WHERE reporting_period BETWEEN ? AND ?",
        (start, end))


def _currency(calls: list[dict]) -> str:
    found = sorted({c["currency"] for c in calls if c.get("currency")})
    return ", ".join(found) or "—"


def _summarise(calls: list[dict]) -> dict[str, Any]:
    out = [c for c in calls if c["direction"] == "Outbound"]
    return {
        "calls": len(calls),
        "outbound": len(out),
        "inbound": len(calls) - len(out),
        "minutes": _minutes(sum(c["duration_seconds"] or 0 for c in calls)),
        "intl_minutes": _minutes(sum(c["duration_seconds"] or 0 for c in out
                                     if c["international"] == 1)),
        "cost": round(sum(c["charge"] or 0 for c in calls), 2),
        "currency": _currency(calls),
    }


def load_pstn_by_site(db: Database, period: str | None = None) -> dict[str, Any]:
    end = period or _latest(db, "vc_pstn_call")
    if not end:
        return {**EMPTY, "explanation": NO_CALL_DATA}
    start = _window(end, REPORT_DAYS)
    calls = _pstn_rows(db, start, end)
    by_site: dict[str, list[dict]] = defaultdict(list)
    for call in calls:
        by_site[_site(call["office_location"])].append(call)
    rows = []
    for site, items in by_site.items():
        rows.append({"site": site, "site_code": f"site:{site}",
                     "users": len({c["user_id"] for c in items if c["user_id"]}),
                     **_summarise(items)})
    rows.sort(key=lambda r: -r["minutes"])
    total = _summarise(calls)
    kpis = [
        {"key": "calls", "label": "PSTN Calls", "value": total["calls"],
         "delta": None},
        {"key": "minutes", "label": "PSTN Minutes", "value": total["minutes"],
         "delta": None},
        {"key": "intl", "label": "International Minutes",
         "value": total["intl_minutes"], "delta": None},
        {"key": "cost", "label": f"Charges ({total['currency']})",
         "value": total["cost"], "delta": None},
    ]
    top = rows[:15]
    return {
        "period": end, "rows": rows, "kpis": kpis,
        "chart": {"labels": [r["site"] for r in top],
                  "series": [{"label": "Outbound minutes", "data": [
                      _minutes(sum(c["duration_seconds"] or 0
                                   for c in by_site[r["site"]]
                                   if c["direction"] == "Outbound"))
                      for r in top]},
                             {"label": "Inbound minutes", "data": [
                      _minutes(sum(c["duration_seconds"] or 0
                                   for c in by_site[r["site"]]
                                   if c["direction"] == "Inbound"))
                      for r in top]}]},
        "explanation": (f"PSTN calls {_window_text(start, end)}. Site is the "
                        "user's Office location in the directory. Charges "
                        "apply to Calling Plan and pay-per-minute calls only; "
                        "Direct Routing calls are billed by the carrier."),
    }


def load_pstn_by_user(db: Database, period: str | None = None,
                      leader: str | None = None) -> dict[str, Any]:
    end = period or _latest(db, "vc_pstn_call")
    if not end:
        return {**EMPTY, "explanation": NO_CALL_DATA}
    start = _window(end, REPORT_DAYS)
    site = leader[5:] if leader and leader.startswith("site:") else None
    by_user: dict[str, list[dict]] = defaultdict(list)
    for call in _pstn_rows(db, start, end):
        if site and _site(call["office_location"]) != site:
            continue
        key = call["user_id"] or call["user_principal_name"] or "(unknown)"
        by_user[key].append(call)
    rows = []
    for items in by_user.values():
        first = items[0]
        rows.append({
            "user": first["display_name"] or first["user_principal_name"] or "—",
            "upn": first["user_principal_name"] or "—",
            "site": _site(first["office_location"]),
            "department": first["department"] or "—",
            **_summarise(items),
            "last_call": max((c["start_utc"] or "")[:10] for c in items) or "—",
        })
    rows.sort(key=lambda r: -r["minutes"])
    total = _summarise([c for items in by_user.values() for c in items])
    kpis = [
        {"key": "users", "label": "Users Calling", "value": len(rows),
         "delta": None},
        {"key": "minutes", "label": "PSTN Minutes", "value": total["minutes"],
         "delta": None},
        {"key": "cost", "label": f"Charges ({total['currency']})",
         "value": total["cost"], "delta": None},
    ]
    scope = f" at {site}" if site else ""
    return {"period": end, "rows": rows, "kpis": kpis, "chart": None,
            "explanation": f"PSTN calls by user{scope}, "
                           f"{_window_text(start, end)}."}


# --- Unused licences ------------------------------------------------------------

def _number_holders(db: Database) -> dict[str, str]:
    period = _latest(db, "vc_number")
    if not period:
        return {}
    return {str(r["assigned_to_id"]).lower(): r["number"] for r in db.query(
        "SELECT assigned_to_id, number FROM vc_number WHERE reporting_period = ?"
        " AND assigned_to_id IS NOT NULL", (period,))}


def _pstn_activity(db: Database, since: str) -> tuple[dict[str, int], dict[str, str]]:
    recent = {r["user_id"]: r["c"] for r in db.query(
        "SELECT user_id, COUNT(*) AS c FROM vc_pstn_call WHERE user_id IS NOT"
        " NULL AND reporting_period >= ? GROUP BY user_id", (since,))}
    last = {r["user_id"]: r["d"] for r in db.query(
        "SELECT user_id, MAX(reporting_period) AS d FROM vc_pstn_call WHERE"
        " user_id IS NOT NULL GROUP BY user_id")}
    return recent, last


def load_unused_licences(db: Database, period: str | None = None) -> dict[str, Any]:
    target = period or _latest(db, "vc_user")
    if not target:
        return {**EMPTY, "explanation": (
            "No Teams Phone licence data has been collected yet. Collect the "
            "Teams Voice module (python scripts\\collect_now.py teams_voice).")}
    users = db.query("SELECT * FROM vc_user WHERE reporting_period = ?",
                     (target,))
    since = _window(target, UNUSED_DAYS)
    recent, last = _pstn_activity(db, since)
    numbers = _number_holders(db)
    rows = []
    disabled = unused = 0
    for user in users:
        uid = user["user_id"]
        pstn = recent.get(uid, 0)
        teams_calls = user["teams_call_count"]
        if not user["account_enabled"]:
            finding = "Account disabled - remove the licence"
            disabled += 1
        elif pstn:
            continue
        elif user["calling_plan"]:
            finding = f"Calling plan unused for {UNUSED_DAYS} days"
            unused += 1
        elif teams_calls == 0:
            finding = f"No PSTN or Teams calls in {UNUSED_DAYS} days"
            unused += 1
        else:
            finding = f"No PSTN calls in {UNUSED_DAYS} days"
            unused += 1
        rows.append({
            "user": user["display_name"] or user["user_principal_name"],
            "upn": user["user_principal_name"],
            "site": _site(user["office_location"]),
            "department": user["department"] or "—",
            "licence": ("Teams Phone" if user["teams_phone"] else "") + (
                f" + {user['calling_plan']}" if user["calling_plan"] else ""),
            "number": numbers.get(uid, "—"),
            "last_pstn": last.get(uid, "None collected"),
            "teams_calls": teams_calls,
            "finding": finding,
        })
    rows.sort(key=lambda r: (not r["finding"].startswith("Account"),
                             not r["finding"].startswith("Calling"),
                             r["site"], (r["user"] or "").lower()))
    kpis = [
        {"key": "licensed", "label": "Teams Phone Users",
         "value": sum(1 for u in users if u["teams_phone"]), "delta": None},
        {"key": "plans", "label": "Calling Plan Users",
         "value": sum(1 for u in users if u["calling_plan"]), "delta": None},
        {"key": "unused", "label": f"No PSTN Calls ({UNUSED_DAYS} days)",
         "value": unused, "delta": None},
        {"key": "disabled", "label": "Disabled But Licensed",
         "value": disabled, "delta": None},
    ]
    first = _first(db, "vc_pstn_call")
    if not first:
        explanation = ("No PSTN call history yet, so every licensed user "
                       "appears unused. " + NO_CALL_DATA)
    elif first > since:
        explanation = (f"PSTN history only goes back to {first}, less than "
                       f"the {UNUSED_DAYS}-day window. Treat 'no PSTN calls' "
                       "as provisional until a full window has been "
                       "collected.")
    else:
        explanation = (f"Licensed users with no PSTN calls since {since}, and "
                       "disabled accounts still holding Teams Phone. Teams "
                       "calls are Teams-to-Teams calls over 90 days from the "
                       "Teams usage report.")
    return {"period": target, "rows": rows, "kpis": kpis, "chart": None,
            "explanation": explanation}


# --- Phone numbers ----------------------------------------------------------------

def load_numbers(db: Database, period: str | None = None) -> dict[str, Any]:
    target = period or _latest(db, "vc_number")
    if not target:
        return {**EMPTY, "explanation": (
            "No phone number data yet. Re-run scripts\\export_call_queues.ps1 "
            "(build v29 or later exports phone numbers too), then collect the "
            "Teams Voice module.")}
    numbers = db.query("SELECT * FROM vc_number WHERE reporting_period = ?",
                       (target,))
    recent, _ = _pstn_activity(db, _window(target, UNUSED_DAYS))
    has_history = bool(_first(db, "vc_pstn_call"))
    queue_names = {}
    for queue in db.query(
            "SELECT name, resource_account_ids FROM cq_queue WHERE"
            " reporting_period = (SELECT MAX(reporting_period) FROM cq_queue)"):
        for ra in (queue["resource_account_ids"] or "").split(","):
            if ra.strip():
                queue_names[ra.strip().lower()] = queue["name"]
    rows = []
    counts = Counter()
    for number in numbers:
        kind = number["assigned_to_kind"]
        holder = number["display_name"] or number["user_principal_name"] or (
            number["assigned_to_id"] or "—")
        if kind == RESOURCE_ACCOUNT:
            queue = queue_names.get(str(number["assigned_to_id"] or "").lower())
            if queue:
                holder = f"{holder} (queue: {queue})"
        if not kind:
            finding, rank = "Unassigned - assign or release", 1
            counts["unassigned"] += 1
        elif number["status"] in DEPARTED:
            finding, rank = ("Holder has left - reassign or release", 0)
            counts["departed"] += 1
        elif (kind == "User" and has_history
              and not recent.get(str(number["assigned_to_id"]).lower())):
            finding, rank = (f"No PSTN calls in {UNUSED_DAYS} days", 2)
            counts["idle"] += 1
        else:
            finding, rank = "OK", 9
        rows.append({
            "number": number["number"],
            "type": number["number_type"] or "—",
            "city": number["city"] or "—",
            "assigned_to": holder if kind else "—",
            "kind": kind or "—",
            "status": number["status"] or "—",
            "finding": finding,
            "_rank": rank,
        })
    rows.sort(key=lambda r: (r["_rank"], r["number"]))
    kpis = [
        {"key": "numbers", "label": "Phone Numbers", "value": len(rows),
         "delta": None},
        {"key": "unassigned", "label": "Unassigned",
         "value": counts["unassigned"], "delta": None},
        {"key": "departed", "label": "Held By Leavers",
         "value": counts["departed"], "delta": None},
        {"key": "idle", "label": f"No PSTN Calls ({UNUSED_DAYS} days)",
         "value": counts["idle"], "delta": None},
    ]
    return {"period": target, "rows": rows, "kpis": kpis, "chart": None,
            "explanation": "Numbers as of the call queue export dated "
                           f"{target}. Account status is as of the last "
                           "collection."}


# --- Call quality --------------------------------------------------------------------

_PAREN = re.compile(r"^[^()]*\((.+)\)\s*$")
_PREFIX = re.compile(r"^(default|communications)\s*-\s*", re.I)


def device_name(raw: str | None) -> str:
    """'Headset Microphone (Jabra Evolve2 65)' -> 'Jabra Evolve2 65'."""
    text = _PREFIX.sub("", (raw or "").strip())
    match = _PAREN.match(text)
    if match:
        text = match.group(1).strip()
    return text or "(Unknown device)"


DIMENSIONS = {
    "site": ("Site", lambda leg: _site(leg["office_location"])),
    "net": ("Network", lambda leg: leg["network_type"] or "Unknown"),
    "dev": ("Device", lambda leg: device_name(leg["capture_device"])),
}


def _legs(db: Database, start: str, end: str) -> list[dict]:
    return db.query("SELECT * FROM vc_leg WHERE reporting_period BETWEEN ? AND ?",
                    (start, end))


def _avg(values: list[float | None]) -> float | None:
    found = [v for v in values if v is not None]
    return round(sum(found) / len(found), 1) if found else None


def _quality_loader(dimension: str):
    label, key_of = DIMENSIONS[dimension]

    def load(db: Database, period: str | None = None) -> dict[str, Any]:
        end = period or _latest(db, "vc_leg")
        if not end:
            return {**EMPTY, "explanation": NO_CALL_DATA}
        start = _window(end, REPORT_DAYS)
        legs = _legs(db, start, end)
        groups: dict[str, list[dict]] = defaultdict(list)
        for leg in legs:
            groups[key_of(leg)].append(leg)
        rows = []
        for name, items in groups.items():
            if dimension == "dev" and len(items) < DEVICE_MIN_LEGS:
                continue
            poor = [i for i in items if i["poor"]]
            reasons = Counter(r.strip() for i in poor
                              for r in (i["poor_reasons"] or "").split(",")
                              if r.strip())
            rows.append({
                "name": name, "code": f"{dimension}:{name}",
                "legs": len(items), "poor": len(poor),
                "poor_rate": len(poor) / len(items) if items else None,
                "reasons": ", ".join(f"{k} {v}" for k, v in
                                     reasons.most_common(3)) or "—",
                "jitter": _avg([i["jitter_ms"] for i in items]),
                "loss": _avg([i["packet_loss_pct"] for i in items]),
                "rtt": _avg([i["round_trip_ms"] for i in items]),
            })
        rows.sort(key=lambda r: (-(r["poor_rate"] or 0), -r["legs"]))
        if dimension == "dev":
            rows = rows[:50]
        poor_total = sum(1 for leg in legs if leg["poor"])
        kpis = [
            {"key": "legs", "label": "Audio Streams Measured",
             "value": len(legs), "delta": None},
            {"key": "poor", "label": "Poor Streams", "value": poor_total,
             "delta": None},
            {"key": "rate", "label": "Poor Rate",
             "value": _pct(poor_total, len(legs)),
             "delta": None},
        ]
        chart_rows = sorted(rows, key=lambda r: -r["legs"])[:15]
        note = (f" Devices with fewer than {DEVICE_MIN_LEGS} streams are not "
                "listed." if dimension == "dev" else "")
        return {
            "period": end, "rows": rows, "kpis": kpis,
            "chart": {"labels": [r["name"] for r in chart_rows],
                      "series": [{"label": "Poor %", "data": [
                          round((r["poor_rate"] or 0) * 100, 1)
                          for r in chart_rows]}]},
            "explanation": (
                f"Teams audio {_window_text(start, end)}, by {label.lower()}. "
                "A stream is poor when the audio a person heard crossed any "
                "Microsoft Call Quality Dashboard threshold: jitter over 30 ms, "
                "packet loss over 10%, round trip over 500 ms, more than 7% of "
                "audio concealed, or degradation over 1.0." + note),
        }

    return load


def load_quality_detail(db: Database, period: str | None = None,
                        leader: str | None = None) -> dict[str, Any]:
    end = period or _latest(db, "vc_leg")
    if not end or not leader or ":" not in leader:
        return {**EMPTY, "period": end}
    dimension, value = leader.split(":", 1)
    if dimension not in DIMENSIONS:
        return {**EMPTY, "period": end}
    label, key_of = DIMENSIONS[dimension]
    start = _window(end, REPORT_DAYS)
    legs = [leg for leg in _legs(db, start, end)
            if leg["poor"] and key_of(leg) == value]
    legs.sort(key=lambda leg: leg["start_utc"] or "", reverse=True)
    rows = [{
        "when": _when(leg["start_utc"]),
        "user": leg["display_name"] or leg["user_principal_name"] or "—",
        "site": _site(leg["office_location"]),
        "network": leg["network_type"] or "—",
        "device": device_name(leg["capture_device"]),
        "platform": leg["platform"] or "—",
        "jitter": leg["jitter_ms"], "loss": leg["packet_loss_pct"],
        "rtt": leg["round_trip_ms"], "concealed": leg["concealed_pct"],
        "reasons": leg["poor_reasons"] or "—",
    } for leg in legs[:DETAIL_LIMIT]]
    more = (f" Showing the newest {DETAIL_LIMIT} of {len(legs)}."
            if len(legs) > DETAIL_LIMIT else "")
    return {"period": end, "rows": rows,
            "kpis": [{"key": "rows", "label": "Poor Streams",
                      "value": len(legs), "delta": None}],
            "chart": None,
            "explanation": f"Poor audio streams for {label.lower()} {value}, "
                           f"{_window_text(start, end)}.{more}"}


# --- Call queue volume ------------------------------------------------------------------

def load_queue_volume(db: Database, period: str | None = None) -> dict[str, Any]:
    end = period or _latest(db, "vc_queue_call")
    if not end:
        return {**EMPTY, "explanation": NO_CALL_DATA + (
            " Queue volume also needs the call queue export, which supplies "
            "each queue's resource account.")}
    start = _window(end, REPORT_DAYS)
    calls = db.query(
        "SELECT * FROM vc_queue_call WHERE reporting_period BETWEEN ? AND ?",
        (start, end))
    by_queue: dict[str, list[dict]] = defaultdict(list)
    names: dict[str, str] = {}
    for call in calls:
        by_queue[call["queue_id"]].append(call)
        names[call["queue_id"]] = call["queue_name"] or call["queue_id"]
    # Queues that took no calls at all are worth seeing too.
    for queue in db.query(
            "SELECT queue_id, name FROM cq_queue WHERE reporting_period ="
            " (SELECT MAX(reporting_period) FROM cq_queue)"):
        by_queue.setdefault(queue["queue_id"], [])
        names.setdefault(queue["queue_id"], queue["name"] or queue["queue_id"])
    rows = []
    for queue_id, items in by_queue.items():
        answered = [c for c in items if c["answered"]]
        waits = [c["wait_seconds"] for c in answered
                 if c["wait_seconds"] is not None]
        talks = [c["talk_seconds"] for c in answered
                 if c["talk_seconds"] is not None]
        rows.append({
            "queue": names[queue_id], "queue_code": f"q:{queue_id}",
            "offered": len(items), "answered": len(answered),
            "missed": len(items) - len(answered),
            "answer_rate": len(answered) / len(items) if items else None,
            "avg_wait": round(sum(waits) / len(waits)) if waits else None,
            "max_wait": max(waits) if waits else None,
            "avg_talk": round(sum(talks) / len(talks) / 60, 1) if talks else None,
        })
    rows.sort(key=lambda r: (r["offered"] == 0,
                             r["answer_rate"] if r["answer_rate"] is not None else 2,
                             -r["offered"]))
    offered = sum(r["offered"] for r in rows)
    answered = sum(r["answered"] for r in rows)
    waits = [c["wait_seconds"] for c in calls
             if c["answered"] and c["wait_seconds"] is not None]
    kpis = [
        {"key": "offered", "label": "Calls Offered", "value": offered,
         "delta": None},
        {"key": "rate", "label": "Answered By An Agent",
         "value": _pct(answered, offered),
         "delta": None},
        {"key": "missed", "label": "Not Answered", "value": offered - answered,
         "delta": None},
        {"key": "wait", "label": "Average Wait (sec)",
         "value": round(sum(waits) / len(waits)) if waits else "n/a",
         "delta": None},
    ]
    top = [r for r in sorted(rows, key=lambda r: -r["offered"]) if r["offered"]][:15]
    return {
        "period": end, "rows": rows, "kpis": kpis,
        "chart": {"labels": [r["queue"] for r in top],
                  "series": [{"label": "Answered", "data": [r["answered"] for r in top]},
                             {"label": "Not answered", "data": [r["missed"] for r in top]}]},
        "explanation": (
            f"Calls that reached each queue's resource account, "
            f"{_window_text(start, end)}. Answered means a person other than "
            "the caller connected with audio. Not answered covers callers who "
            "hung up and calls that timed out or overflowed to voicemail or "
            "another target. Queues with no calls are listed last."),
    }


def load_queue_calls(db: Database, period: str | None = None,
                     leader: str | None = None) -> dict[str, Any]:
    end = period or _latest(db, "vc_queue_call")
    if not end or not leader or not leader.startswith("q:"):
        return {**EMPTY, "period": end}
    queue_id = leader[2:]
    start = _window(end, REPORT_DAYS)
    calls = db.query(
        "SELECT * FROM vc_queue_call WHERE queue_id = ? AND reporting_period"
        " BETWEEN ? AND ? ORDER BY start_utc DESC", (queue_id, start, end))
    name = calls[0]["queue_name"] if calls else queue_id
    rows = [{
        "when": _when(c["start_utc"]),
        "caller": c["caller"] or "—",
        "outcome": "Answered" if c["answered"] else "Not answered",
        "answered_by": c["answered_by"] or "—",
        "wait": c["wait_seconds"],
        "duration": _minutes(c["duration_seconds"]),
    } for c in calls[:DETAIL_LIMIT]]
    missed = sum(1 for c in calls if not c["answered"])
    return {"period": end, "rows": rows,
            "kpis": [{"key": "calls", "label": "Calls", "value": len(calls),
                      "delta": None},
                     {"key": "missed", "label": "Not Answered", "value": missed,
                      "delta": None}],
            "chart": None,
            "explanation": f"Calls to {name}, {_window_text(start, end)}, "
                           "newest first."}


# --- Definitions ------------------------------------------------------------------------

_QUALITY_COLUMNS = (
    Column("legs", "Streams", "number"),
    Column("poor", "Poor", "number"),
    Column("poor_rate", "Poor %", "percent"),
    Column("reasons", "Main Causes"),
    Column("jitter", "Avg Jitter (ms)", "number"),
    Column("loss", "Avg Loss (%)", "number"),
    Column("rtt", "Avg Round Trip (ms)", "number"),
)
_QUALITY_KPIS = (
    KpiTile("legs", "Audio Streams Measured"),
    KpiTile("poor", "Poor Streams", higher_is_better=False),
    KpiTile("rate", "Poor Rate", kind="text", higher_is_better=False),
)


def _quality_report(dimension: str, key: str, title: str, description: str):
    label, _ = DIMENSIONS[dimension]
    return ReportDefinition(
        module=MODULE, key=key, title=title, description=description,
        visualization="bar", loader=_quality_loader(dimension),
        columns=(Column("name", label, drill_to="quality_detail",
                        drill_key="code"),) + _QUALITY_COLUMNS,
        kpis=_QUALITY_KPIS, minimum_role=Role.VIEWER)


_USAGE_COLUMNS = (
    Column("calls", "Calls", "number"),
    Column("outbound", "Outbound", "number"),
    Column("inbound", "Inbound", "number"),
    Column("minutes", "Minutes", "number"),
    Column("intl_minutes", "Intl Minutes", "number"),
    Column("cost", "Charges", "number"),
    Column("currency", "Currency"),
)

DEFINITIONS = (
    ReportDefinition(
        module=MODULE, key="pstn_by_site", title="PSTN Usage by Site",
        description="Phone (PSTN) calls, minutes and charges by office over "
                    "the last 30 days. Select a site to see its users.",
        visualization="stacked_bar", loader=load_pstn_by_site,
        columns=(Column("site", "Site", drill_to="pstn_by_user",
                        drill_key="site_code"),
                 Column("users", "Users", "number")) + _USAGE_COLUMNS,
        kpis=(KpiTile("calls", "PSTN Calls"), KpiTile("minutes", "PSTN Minutes"),
              KpiTile("intl", "International Minutes"),
              KpiTile("cost", "Charges", higher_is_better=False)),
        minimum_role=Role.VIEWER),
    ReportDefinition(
        module=MODULE, key="pstn_by_user", title="PSTN Usage by User",
        description="Phone (PSTN) calls, minutes and charges per person over "
                    "the last 30 days.",
        visualization="table", loader=load_pstn_by_user,
        columns=(Column("user", "User"), Column("upn", "UPN"),
                 Column("site", "Site"), Column("department", "Department"))
                + _USAGE_COLUMNS + (Column("last_call", "Last Call", "date"),),
        kpis=(KpiTile("users", "Users Calling"),
              KpiTile("minutes", "PSTN Minutes"),
              KpiTile("cost", "Charges", higher_is_better=False)),
        minimum_role=Role.ANALYST),
    ReportDefinition(
        module=MODULE, key="unused_licences", title="Unused Teams Phone Licences",
        description="Teams Phone and calling plan licences with no PSTN calls "
                    "in 90 days, and disabled accounts still licensed.",
        visualization="table", loader=load_unused_licences,
        columns=(Column("user", "User"), Column("upn", "UPN"),
                 Column("site", "Site"), Column("department", "Department"),
                 Column("licence", "Licence"), Column("number", "Number"),
                 Column("last_pstn", "Last PSTN Call"),
                 Column("teams_calls", "Teams Calls (90d)", "number"),
                 Column("finding", "Finding")),
        kpis=(KpiTile("licensed", "Teams Phone Users"),
              KpiTile("plans", "Calling Plan Users"),
              KpiTile("unused", "No PSTN Calls", higher_is_better=False),
              KpiTile("disabled", "Disabled But Licensed",
                      higher_is_better=False)),
        minimum_role=Role.ANALYST),
    ReportDefinition(
        module=MODULE, key="phone_numbers", title="Phone Numbers",
        description="Every Teams phone number: unassigned numbers, numbers "
                    "held by people who have left, and numbers not used in "
                    "90 days.",
        visualization="table", loader=load_numbers,
        columns=(Column("number", "Number"), Column("type", "Type"),
                 Column("city", "City"), Column("assigned_to", "Assigned To"),
                 Column("kind", "Assigned As"), Column("status", "Account"),
                 Column("finding", "Finding")),
        kpis=(KpiTile("numbers", "Phone Numbers"),
              KpiTile("unassigned", "Unassigned", higher_is_better=False),
              KpiTile("departed", "Held By Leavers", higher_is_better=False),
              KpiTile("idle", "No PSTN Calls", higher_is_better=False)),
        minimum_role=Role.VIEWER),
    _quality_report("site", "quality_by_site", "Call Quality by Site",
                    "Poor Teams audio by office over the last 30 days. "
                    "Select a site to see the poor calls."),
    _quality_report("net", "quality_by_network", "Call Quality by Network",
                    "Poor Teams audio by connection type - wired, Wi-Fi, "
                    "mobile, VPN - over the last 30 days."),
    _quality_report("dev", "quality_by_device", "Call Quality by Device",
                    "Poor Teams audio by microphone / headset over the last "
                    "30 days."),
    ReportDefinition(
        module=MODULE, key="quality_detail", title="Poor Call Detail",
        description="The poor audio streams behind one site, network type or "
                    "device.",
        visualization="table", loader=load_quality_detail,
        columns=(Column("when", "When"), Column("user", "User"),
                 Column("site", "Site"), Column("network", "Network"),
                 Column("device", "Device"), Column("platform", "Platform"),
                 Column("jitter", "Jitter (ms)", "number"),
                 Column("loss", "Loss (%)", "number"),
                 Column("rtt", "Round Trip (ms)", "number"),
                 Column("concealed", "Concealed (%)", "number"),
                 Column("reasons", "Why Poor")),
        minimum_role=Role.ANALYST, hidden=True),
    ReportDefinition(
        module=MODULE, key="queue_volume", title="Call Queue Volume",
        description="Calls offered, answered and not answered per call queue "
                    "over the last 30 days, with wait times. Select a queue "
                    "to see its calls.",
        visualization="stacked_bar", loader=load_queue_volume,
        columns=(Column("queue", "Queue", drill_to="queue_calls",
                        drill_key="queue_code"),
                 Column("offered", "Offered", "number"),
                 Column("answered", "Answered", "number"),
                 Column("missed", "Not Answered", "number"),
                 Column("answer_rate", "Answer Rate", "percent"),
                 Column("avg_wait", "Avg Wait (sec)", "number"),
                 Column("max_wait", "Longest Wait (sec)", "number"),
                 Column("avg_talk", "Avg Talk (min)", "number")),
        kpis=(KpiTile("offered", "Calls Offered"),
              KpiTile("rate", "Answered By An Agent", kind="text"),
              KpiTile("missed", "Not Answered", higher_is_better=False),
              KpiTile("wait", "Average Wait (sec)", higher_is_better=False)),
        minimum_role=Role.VIEWER),
    ReportDefinition(
        module=MODULE, key="queue_calls", title="Call Queue Calls",
        description="Individual calls to one call queue.",
        visualization="table", loader=load_queue_calls,
        columns=(Column("when", "When"), Column("caller", "Caller"),
                 Column("outcome", "Outcome"),
                 Column("answered_by", "Answered By"),
                 Column("wait", "Wait (sec)", "number"),
                 Column("duration", "Duration (min)", "number")),
        minimum_role=Role.ANALYST, hidden=True),
)
