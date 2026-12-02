"""Teams Voice usage and quality collectors (ADR-0003, ADR-0009).

Four collectors, all through the shared Graph client:

  * vc_user        - who holds Teams Phone / a calling plan, plus Teams call
                     activity over 90 days (users + subscribedSkus +
                     getTeamsUserActivityUserDetail)
  * vc_pstn_call   - every PSTN call, Calling Plan / Operator Connect and
                     Direct Routing (getPstnCalls, getDirectRoutingCalls)
  * vc_queue_call  - calls that reached a call queue's resource account
  * vc_leg         - per-user audio quality, network and device

The last two come from the same call records. One day's records are read once
and shared, so the second collector costs nothing extra.

Permissions: CallRecords.Read.All is the only new one. A Teams Administrator
directory role does NOT stand in for it - call records are served only to
apps holding the Graph application permission.

Day-keyed: each collector is handed the UTC date it is collecting and asks
Graph for exactly that day. Re-looks replace a day rather than append.
"""
from __future__ import annotations

import csv
import io
import logging
import os
import re
import time
from datetime import date, timedelta
from typing import Any

from m365insights.platform.graph.collector import CollectorDefinition

from . import directory
from .collector import ExportMissing, read_export

log = logging.getLogger(__name__)

# --- Settings -----------------------------------------------------------

def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


PSTN_RELOOK_DAYS = _int_env("VOICE_PSTN_RELOOK_DAYS", 3)
CALL_RECORD_RELOOK_DAYS = _int_env("VOICE_CALL_RECORD_RELOOK_DAYS", 1)

# Microsoft Call Quality Dashboard poor-audio thresholds. A leg is poor when
# any one is crossed.
POOR_JITTER_MS = 30.0
POOR_PACKET_LOSS_PCT = 10.0
POOR_ROUND_TRIP_MS = 500.0
POOR_CONCEALED_PCT = 7.0
POOR_DEGRADATION = 1.0

USER_TABLE, PSTN_TABLE = "vc_user", "vc_pstn_call"
QUEUE_CALL_TABLE, LEG_TABLE = "vc_queue_call", "vc_leg"

USER_COLUMNS = (
    "reporting_period", "collected_utc", "run_id", "user_id",
    "user_principal_name", "display_name", "account_enabled", "department",
    "office_location", "usage_location", "teams_phone", "calling_plan",
    "comms_credits", "teams_call_count", "teams_last_activity",
)
PSTN_COLUMNS = (
    "reporting_period", "collected_utc", "run_id", "call_id", "source",
    "user_id", "user_principal_name", "display_name", "office_location",
    "department", "start_utc", "duration_seconds", "call_type", "direction",
    "international", "caller_number", "callee_number", "destination",
    "charge", "currency", "successful", "final_sip_code",
)
QUEUE_CALL_COLUMNS = (
    "reporting_period", "collected_utc", "run_id", "call_id", "queue_id",
    "queue_name", "start_utc", "end_utc", "caller", "answered",
    "answered_by", "wait_seconds", "talk_seconds", "duration_seconds",
)
LEG_COLUMNS = (
    "reporting_period", "collected_utc", "run_id", "call_id", "leg_id",
    "call_type", "start_utc", "user_id", "user_principal_name",
    "display_name", "office_location", "platform", "product", "network_type",
    "wifi_band", "wifi_signal", "subnet", "capture_device", "render_device",
    "jitter_ms", "packet_loss_pct", "round_trip_ms", "concealed_pct",
    "degradation", "poor", "poor_reasons",
)


# --- Small helpers --------------------------------------------------------

_DURATION = re.compile(
    r"^P(?:(?P<d>[\d.]+)D)?(?:T(?:(?P<h>[\d.]+)H)?(?:(?P<m>[\d.]+)M)?"
    r"(?:(?P<s>[\d.]+)S)?)?$")


def duration_ms(value: Any) -> float | None:
    """ISO 8601 duration (PT0.015S) to milliseconds."""
    if value in (None, ""):
        return None
    match = _DURATION.match(str(value).strip())
    if not match:
        return None
    parts = {k: float(v) for k, v in match.groupdict().items() if v}
    seconds = (parts.get("d", 0) * 86400 + parts.get("h", 0) * 3600
               + parts.get("m", 0) * 60 + parts.get("s", 0))
    return round(seconds * 1000, 1)


def _num(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    number = _num(value)
    return int(round(number)) if number is not None else None


def _seconds_between(start: str | None, end: str | None) -> int | None:
    from datetime import datetime

    if not start or not end:
        return None
    try:
        a = datetime.fromisoformat(start.replace("Z", "+00:00"))
        b = datetime.fromisoformat(end.replace("Z", "+00:00"))
    except ValueError:
        return None
    return max(0, int((b - a).total_seconds()))


def _day_bounds(period: str) -> tuple[str, str]:
    day = date.fromisoformat(period)
    return day.isoformat(), (day + timedelta(days=1)).isoformat()


def _is_not_found(exc: Exception) -> bool:
    text = str(exc)
    return " 404" in text or "NotFound" in text


def _identities(endpoint: dict | None) -> dict[str, dict]:
    """The identity facets of a call record endpoint: user, phone,
    applicationInstance, application, guest ..."""
    identity = (endpoint or {}).get("identity") or {}
    return {k: v for k, v in identity.items() if isinstance(v, dict)}


def _user_id(endpoint: dict | None) -> str | None:
    user = _identities(endpoint).get("user") or {}
    return str(user["id"]).lower() if user.get("id") else None


def _all_ids(endpoint: dict | None) -> set[str]:
    return {str(v["id"]).lower() for v in _identities(endpoint).values()
            if v.get("id")}


# --- Teams Phone users ----------------------------------------------------

def _teams_activity(client: Any) -> dict[str, dict]:
    """Teams call count and last activity per user over 90 days.

    Keyed by object id and by lowercased UPN. If the tenant conceals report
    identities neither key matches and the counts are simply absent.
    """
    try:
        text = client.get_report_csv(
            "reports/getTeamsUserActivityUserDetail(period='D90')"
            "?$format=text/csv")
    except Exception as exc:  # noqa: BLE001 - optional enrichment only
        log.warning("Teams user activity report unavailable: %s", exc)
        return {}
    if isinstance(text, bytes):
        text = text.decode("utf-8-sig", "replace")
    found: dict[str, dict] = {}
    reader = csv.DictReader(io.StringIO(str(text).lstrip("\ufeff")))
    for record in reader:
        norm = {"".join(c for c in (k or "").lower() if c.isalnum()): v
                for k, v in record.items()}
        info = {"calls": _int(norm.get("callcount")),
                "last": (norm.get("lastactivitydate") or None)}
        for key in (norm.get("userid"), norm.get("userprincipalname")):
            if key:
                found[key.strip().lower()] = info
    return found


def fetch_users(client: Any) -> dict[str, Any]:
    return {"directory": directory.load(client),
            "activity": _teams_activity(client)}


def parse_users(payload: dict[str, Any]) -> list[dict]:
    plans = payload["directory"]["plans"]
    activity = payload.get("activity") or {}
    rows = []
    for user_id, user in payload["directory"]["users"].items():
        voice = directory.classify(user, plans)
        if not (voice["teams_phone"] or voice["calling_plan"]):
            continue
        upn = (user.get("userPrincipalName") or "").lower()
        used = activity.get(user_id) or activity.get(upn) or {}
        rows.append({
            "user_id": user_id,
            "user_principal_name": user.get("userPrincipalName"),
            "display_name": user.get("displayName"),
            "account_enabled": 0 if user.get("accountEnabled") is False else 1,
            "department": user.get("department"),
            "office_location": user.get("officeLocation"),
            "usage_location": user.get("usageLocation"),
            "teams_phone": 1 if voice["teams_phone"] else 0,
            "calling_plan": voice["calling_plan"],
            "comms_credits": 1 if voice["comms_credits"] else 0,
            "teams_call_count": used.get("calls"),
            "teams_last_activity": used.get("last"),
        })
    return rows


# --- PSTN and Direct Routing call logs -------------------------------------

def fetch_pstn(client: Any, period: str) -> dict[str, Any]:
    start, end = _day_bounds(period)
    window = f"(fromDateTime={start},toDateTime={end})"
    return {
        "period": period,
        "pstn": list(client.get_paged(
            f"communications/callRecords/getPstnCalls{window}")),
        "direct": list(client.get_paged(
            f"communications/callRecords/getDirectRoutingCalls{window}")),
        "directory": directory.load(client),
    }


def _direction(call_type: str | None) -> str:
    text = (call_type or "").lower()
    inbound = text.startswith("byotin") or "_in" in text or text.endswith("in")
    return "Inbound" if inbound else "Outbound"


def parse_pstn(payload: dict[str, Any]) -> list[dict]:
    period = payload["period"]
    people = payload.get("directory")
    rows = []
    for source, records in (("Calling Plan", payload.get("pstn") or []),
                            ("Direct Routing", payload.get("direct") or [])):
        for record in records:
            started = record.get("startDateTime") or record.get("inviteDateTime")
            # toDateTime is inclusive: drop a call that belongs to the next day.
            if started and str(started)[:10] != period:
                continue
            person = directory.lookup(people, record.get("userId"))
            context = (record.get("destinationContext") or "").lower()
            call_type = record.get("callType")
            rows.append({
                "call_id": str(record.get("id") or record.get("callId")
                               or record.get("correlationId")),
                "source": source,
                "user_id": (str(record["userId"]).lower()
                            if record.get("userId") else None),
                "user_principal_name": record.get("userPrincipalName")
                                       or person.get("userPrincipalName"),
                "display_name": record.get("userDisplayName")
                                or person.get("displayName"),
                "office_location": person.get("officeLocation"),
                "department": person.get("department"),
                "start_utc": started,
                "duration_seconds": _int(record.get("duration")),
                "call_type": call_type,
                "direction": _direction(call_type),
                "international": (1 if context == "international" else
                                  0 if context else None),
                "caller_number": record.get("callerNumber"),
                "callee_number": record.get("calleeNumber"),
                "destination": record.get("destinationName"),
                "charge": _num(record.get("charge")),
                "currency": record.get("currency"),
                "successful": (1 if record.get("successfulCall", True)
                               not in (False, "false", "False") else 0),
                "final_sip_code": _int(record.get("finalSipCode")),
            })
    return rows


# --- Call records (shared by queue calls and quality) ---------------------

_record_cache: dict[str, tuple[float, list[dict]]] = {}
_RECORD_CACHE_SECONDS = 2 * 3600


def call_records(client: Any, period: str) -> list[dict]:
    """Every call record that started on `period` (UTC), with its sessions
    and segments.

    One request per call for the sessions - Graph does not expand them on the
    list. Read once per day and shared by both collectors.
    """
    cached = _record_cache.get(period)
    if cached and time.time() - cached[0] < _RECORD_CACHE_SECONDS:
        return cached[1]
    start, end = _day_bounds(period)
    records = []
    for record in client.get_paged(
            "communications/callRecords?$filter=startDateTime ge "
            f"{start}T00:00:00Z and startDateTime lt {end}T00:00:00Z"):
        try:
            record["sessions"] = list(client.get_paged(
                f"communications/callRecords/{record['id']}/sessions"
                "?$expand=segments"))
        except Exception as exc:  # noqa: BLE001
            # A record that disappears between list and read is skipped;
            # anything else fails the run rather than producing a short day.
            if not _is_not_found(exc):
                raise
            continue
        records.append(record)
    log.info("Read %s call record(s) for %s", len(records), period)
    # Keep only a few days in memory during a backfill.
    for old in sorted(_record_cache)[:-3]:
        _record_cache.pop(old, None)
    _record_cache[period] = (time.time(), records)
    return records


def reset_cache() -> None:
    _record_cache.clear()


# --- Call queue volume ------------------------------------------------------

def _queue_map() -> dict[str, dict]:
    """Resource account object id -> queue, from the call queue export."""
    try:
        payload = read_export()
    except ExportMissing:
        return {}
    found: dict[str, dict] = {}
    for queue in payload["queues"]:
        accounts = queue.get("resourceAccounts") or []
        if isinstance(accounts, dict):
            accounts = [accounts]
        for account in accounts:
            if account.get("objectId"):
                found[str(account["objectId"]).lower()] = {
                    "queue_id": queue.get("queueId") or queue.get("name"),
                    "name": queue.get("name")}
    return found


def fetch_queue_calls(client: Any, period: str) -> dict[str, Any]:
    queues = _queue_map()
    records = call_records(client, period) if queues else []
    return {"period": period, "queues": queues, "records": records,
            "directory": directory.load(client) if records else None}


def _answered(session: dict) -> bool:
    """A session that connected: no failure and some media exchanged."""
    if session.get("failureInfo"):
        return False
    for segment in session.get("segments") or []:
        if segment.get("failureInfo"):
            continue
        for media in segment.get("media") or []:
            if media.get("streams"):
                return True
    return False


def _caller(record: dict, people: dict | None) -> tuple[str | None, str | None]:
    """Who rang: the caller of the earliest session. Returns (label, user id)."""
    sessions = sorted(record.get("sessions") or [],
                      key=lambda s: s.get("startDateTime") or "")
    for session in sessions:
        identities = _identities(session.get("caller"))
        phone = identities.get("phone") or {}
        if phone.get("id"):
            return phone["id"], None
        user = identities.get("user") or {}
        if user.get("id"):
            person = directory.lookup(people, user["id"])
            return (person.get("userPrincipalName") or user.get("displayName")
                    or user["id"]), str(user["id"]).lower()
    return None, None


def parse_queue_calls(payload: dict[str, Any]) -> list[dict]:
    """One row per call per queue it reached.

    Answered: a session between the caller side and a person other than the
    caller that connected with media. Wait is from the start of the call to
    that session. A call with no such session was not answered by an agent -
    it was abandoned, timed out or overflowed to voicemail or elsewhere.
    """
    queues = payload["queues"]
    people = payload.get("directory")
    rows = []
    for record in payload["records"]:
        sessions = record.get("sessions") or []
        ids = set()
        for session in sessions:
            ids |= _all_ids(session.get("caller")) | _all_ids(session.get("callee"))
        reached = {queues[i]["queue_id"]: queues[i] for i in ids if i in queues}
        if not reached:
            continue
        caller, caller_id = _caller(record, people)
        agent_sessions = []
        for session in sessions:
            if not _answered(session):
                continue
            for side in ("caller", "callee"):
                uid = _user_id(session.get(side))
                if uid and uid != caller_id and uid not in queues:
                    agent_sessions.append((session, uid))
                    break
        agent_sessions.sort(key=lambda s: s[0].get("startDateTime") or "")
        start, end = record.get("startDateTime"), record.get("endDateTime")
        answered_by = wait = talk = None
        if agent_sessions:
            first, uid = agent_sessions[0]
            person = directory.lookup(people, uid)
            answered_by = person.get("userPrincipalName") or uid
            wait = _seconds_between(start, first.get("startDateTime"))
            talk = _seconds_between(first.get("startDateTime"),
                                    first.get("endDateTime"))
        for queue in reached.values():
            rows.append({
                "call_id": record.get("id"),
                "queue_id": queue["queue_id"],
                "queue_name": queue["name"],
                "start_utc": start,
                "end_utc": end,
                "caller": caller,
                "answered": 1 if agent_sessions else 0,
                "answered_by": answered_by,
                "wait_seconds": wait,
                "talk_seconds": talk,
                "duration_seconds": _seconds_between(start, end),
            })
    return rows


# --- Call quality -------------------------------------------------------------

_NETWORK = {"wired": "Wired", "wifi": "Wi-Fi", "mobile": "Mobile",
            "tunnel": "VPN", "unknown": "Unknown"}


def fetch_legs(client: Any, period: str) -> dict[str, Any]:
    return {"period": period, "records": call_records(client, period),
            "directory": directory.load(client)}


def poor_reasons(metrics: dict[str, float | None]) -> list[str]:
    reasons = []
    if (metrics["jitter_ms"] or 0) > POOR_JITTER_MS:
        reasons.append("Jitter")
    if (metrics["packet_loss_pct"] or 0) > POOR_PACKET_LOSS_PCT:
        reasons.append("Packet loss")
    if (metrics["round_trip_ms"] or 0) > POOR_ROUND_TRIP_MS:
        reasons.append("Latency")
    if (metrics["concealed_pct"] or 0) > POOR_CONCEALED_PCT:
        reasons.append("Audio gaps")
    if (metrics["degradation"] or 0) > POOR_DEGRADATION:
        reasons.append("Degradation")
    return reasons


def _metrics(stream: dict) -> dict[str, float | None]:
    loss = _num(stream.get("averagePacketLossRate"))
    concealed = _num(stream.get("averageRatioOfConcealedSamples"))
    return {
        "jitter_ms": duration_ms(stream.get("averageJitter")),
        "packet_loss_pct": round(loss * 100, 2) if loss is not None else None,
        "round_trip_ms": duration_ms(stream.get("averageRoundTripTime")),
        "concealed_pct": (round(concealed * 100, 2)
                          if concealed is not None else None),
        "degradation": _num(stream.get("averageAudioDegradation")),
    }


def parse_legs(payload: dict[str, Any]) -> list[dict]:
    """One row per user per audio segment, describing what that user heard.

    The stream a user hears is the one flowing towards them, so the caller's
    row uses calleeToCaller and the callee's uses callerToCallee. Their own
    network and device are attached. Segments without measurements (very short
    or failed) are skipped rather than counted as good.
    """
    people = payload.get("directory")
    rows = []
    for record in payload["records"]:
        for session in record.get("sessions") or []:
            for segment in session.get("segments") or []:
                for media in segment.get("media") or []:
                    if "audio" not in str(media.get("label") or "").lower():
                        continue
                    streams = media.get("streams") or []
                    for side, inbound in (("caller", "calleetocaller"),
                                          ("callee", "callertocallee")):
                        endpoint = segment.get(side)
                        uid = _user_id(endpoint)
                        if not uid:
                            continue
                        heard = [s for s in streams if str(
                            s.get("streamDirection") or "").lower() == inbound]
                        if not heard:
                            continue
                        metrics = _metrics(heard[0])
                        if all(v is None for v in metrics.values()):
                            continue
                        network = media.get(f"{side}Network") or {}
                        device = media.get(f"{side}Device") or {}
                        agent = (endpoint or {}).get("userAgent") or {}
                        person = directory.lookup(people, uid)
                        reasons = poor_reasons(metrics)
                        rows.append({
                            "call_id": record.get("id"),
                            "leg_id": f"{segment.get('id')}:{side}:"
                                      f"{media.get('label')}",
                            "call_type": record.get("type"),
                            "start_utc": segment.get("startDateTime"),
                            "user_id": uid,
                            "user_principal_name": person.get("userPrincipalName"),
                            "display_name": person.get("displayName") or (
                                _identities(endpoint).get("user") or {}).get(
                                "displayName"),
                            "office_location": person.get("officeLocation"),
                            "platform": agent.get("platform"),
                            "product": agent.get("productFamily"),
                            "network_type": _NETWORK.get(str(
                                network.get("connectionType") or "unknown").lower(),
                                "Unknown"),
                            "wifi_band": network.get("wifiBand"),
                            "wifi_signal": _int(network.get("wifiSignalStrength")),
                            "subnet": network.get("subnet"),
                            "capture_device": device.get("captureDeviceName"),
                            "render_device": device.get("renderDeviceName"),
                            **metrics,
                            "poor": 1 if reasons else 0,
                            "poor_reasons": ", ".join(reasons) or None,
                        })
    return rows


# --- Definitions ----------------------------------------------------------------

USERS = CollectorDefinition(
    module="teams_voice",
    dataset="phone_users",
    graph_endpoint="users, subscribedSkus, getTeamsUserActivityUserDetail(D90)",
    graph_version="v1.0",
    permissions=("User.Read.All", "Organization.Read.All", "Reports.Read.All"),
    period="current",
    schedule="daily",
    key_fields=("reporting_period", "user_id"),
    retention="configuration",
    table=USER_TABLE,
    columns=USER_COLUMNS,
    parser=parse_users,
    fetcher=fetch_users,
    relook_days=0,
)

PSTN = CollectorDefinition(
    module="teams_voice",
    dataset="pstn_calls",
    graph_endpoint="communications/callRecords/getPstnCalls, "
                   "getDirectRoutingCalls",
    graph_version="v1.0",
    permissions=("CallRecords.Read.All",),
    period="current",
    schedule="daily",
    key_fields=("reporting_period", "call_id"),
    retention="call_detail",
    table=PSTN_TABLE,
    columns=PSTN_COLUMNS,
    parser=parse_pstn,
    fetcher=fetch_pstn,
    relook_days=PSTN_RELOOK_DAYS,
)

# Queue calls before legs: the legs collector reuses the day's call records
# the queue collector has just read.
QUEUE_CALLS = CollectorDefinition(
    module="teams_voice",
    dataset="queue_calls",
    graph_endpoint="communications/callRecords (+ sessions)",
    graph_version="v1.0",
    permissions=("CallRecords.Read.All",),
    period="current",
    schedule="daily",
    key_fields=("reporting_period", "call_id", "queue_id"),
    retention="call_detail",
    table=QUEUE_CALL_TABLE,
    columns=QUEUE_CALL_COLUMNS,
    parser=parse_queue_calls,
    fetcher=fetch_queue_calls,
    relook_days=CALL_RECORD_RELOOK_DAYS,
)

LEGS = CollectorDefinition(
    module="teams_voice",
    dataset="call_quality",
    graph_endpoint="communications/callRecords (+ sessions)",
    graph_version="v1.0",
    permissions=("CallRecords.Read.All",),
    period="current",
    schedule="daily",
    key_fields=("reporting_period", "leg_id"),
    retention="call_detail",
    table=LEG_TABLE,
    columns=LEG_COLUMNS,
    parser=parse_legs,
    fetcher=fetch_legs,
    relook_days=CALL_RECORD_RELOOK_DAYS,
)

DEFINITIONS = (USERS, PSTN, QUEUE_CALLS, LEGS)
DAILY = (PSTN, QUEUE_CALLS, LEGS)
