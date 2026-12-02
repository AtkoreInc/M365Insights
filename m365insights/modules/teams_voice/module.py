"""Teams Voice module (ADR-0001, ADR-0008, ADR-0009).

Call queue health, PSTN usage, Teams Phone licences and numbers, call queue
volume and call quality.

Data flow:
  1. scripts/export_call_queues.ps1 (Teams PowerShell) writes the queues,
     their members and the tenant's phone numbers to CALL_QUEUE_EXPORT_PATH.
  2. The daily job reads that file and checks every member and number holder
     against the directory, so a person disabled after the export is caught.
  3. The same job reads Teams Phone licences, PSTN call logs and call records
     from Graph (CallRecords.Read.All), one UTC day at a time, re-looking the
     last few days because Microsoft publishes call data with a delay.
"""
from __future__ import annotations

import logging
import os
from datetime import date, timedelta

from flask import Blueprint

from m365insights.platform.graph.collector import registry as collector_registry
from m365insights.platform.modules.registry import ModuleDefinition
from m365insights.platform.reporting.definitions import registry as report_registry
from m365insights.platform.scheduler.scheduler import JobDefinition

from . import calls, reports, voice_reports
from .collector import AGENTS, NUMBERS, QUEUES, skip_reason
from .collector import DEFINITIONS as QUEUE_COLLECTORS

log = logging.getLogger(__name__)

bp = Blueprint("teams_voice", __name__)


@bp.route("/")
def home():
    from m365insights.platform.reporting.views import render_module_home

    return render_module_home("teams_voice")


def _days(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, "").strip() or default))
    except ValueError:
        return default


# Call detail is per person, so it is not kept forever (ADR-0005).
RETENTION = {
    "vc_pstn_call": _days("VOICE_RETENTION_DAYS", 400),
    "vc_queue_call": _days("VOICE_RETENTION_DAYS", 400),
    "vc_leg": _days("VOICE_QUALITY_RETENTION_DAYS", 180),
    "vc_user": 35,
}


def prune(db) -> int:
    removed = 0
    with db.write() as conn:
        for table, days in RETENTION.items():
            cutoff = (date.today() - timedelta(days=days)).isoformat()
            cur = conn.execute(
                f"DELETE FROM {table} WHERE reporting_period < ?", (cutoff,))
            removed += cur.rowcount or 0
    return removed


def _explain(exc: Exception) -> str:
    text = str(exc)
    if " 403" in text or "Forbidden" in text or "Authorization" in text:
        return ("access denied - grant the collection app the "
                "CallRecords.Read.All application permission (admin consent)")
    return text[:300]


def collect_all(collector_service, db) -> str:
    """Everything Teams Voice collects, each part independent of the others.

    A missing export skips the queue and number parts only; a missing
    CallRecords.Read.All fails the call parts only. Any failure is raised at
    the end so the job is recorded as failed, after the rest has run.
    """
    done: list[str] = []
    failed: list[str] = []

    reason = skip_reason()
    if reason:
        done.append(f"call queues skipped ({reason})")
    else:
        for definition in (QUEUES, AGENTS, NUMBERS):
            try:
                result = collector_service.run(definition)
                done.append(f"{result['rows']} {definition.dataset}")
            except Exception as exc:  # noqa: BLE001 - reported below
                failed.append(f"{definition.dataset}: {_explain(exc)}")

    try:
        result = collector_service.run(calls.USERS,
                                       period=date.today().isoformat())
        done.append(f"{result['rows']} phone_users")
    except Exception as exc:  # noqa: BLE001
        failed.append(f"phone_users: {_explain(exc)}")

    for definition in calls.DAILY:
        try:
            results = collector_service.run_with_relook(definition)
            done.append(f"{sum(r['rows'] for r in results)} "
                        f"{definition.dataset}")
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{definition.dataset}: {_explain(exc)}")

    removed = prune(db)
    if removed:
        done.append(f"{removed} expired row(s) removed")
    summary = "Collected " + ", ".join(done)
    if failed:
        raise RuntimeError(summary + ". FAILED: " + "; ".join(failed))
    return summary


def setup(app) -> None:
    for definition in QUEUE_COLLECTORS + calls.DEFINITIONS:
        collector_registry.register(definition)
    for definition in reports.DEFINITIONS + voice_reports.DEFINITIONS:
        report_registry.register(definition)

    scheduler = app.config["SCHEDULER"]
    collector_service = app.config.get("COLLECTOR_SERVICE")

    if collector_service:
        def collect() -> str:
            return collect_all(collector_service, collector_service.db)

        scheduler.register(JobDefinition(
            name="teams_voice.collect",
            job_type="collection",
            func=collect,
            # Daily: account status is re-checked every day so a leaver shows
            # the day after their account is disabled, and call data arrives
            # a day at a time.
            interval_minutes=24 * 60,
        ))


MODULE = ModuleDefinition(
    key="teams_voice",
    title="Teams Voice",
    description="Call queue health and volume, PSTN usage, Teams Phone "
                "licences and numbers, and call quality.",
    blueprint=bp,
    order=30,
    setup=setup,
)
