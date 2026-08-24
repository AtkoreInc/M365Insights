"""Copilot Adoption module.

The first module, and the proof that the framework works: it contributes a
collector definition, three report definitions and two scheduled jobs, and
writes no paging, retry, template or export code of its own.
"""
from __future__ import annotations

from flask import Blueprint, redirect, url_for

from m365insights.platform.graph.collector import registry as collector_registry
from m365insights.platform.modules.registry import ModuleDefinition
from m365insights.platform.reporting.definitions import registry as report_registry
from m365insights.platform.scheduler.scheduler import JobDefinition

from . import aggregation, reports
from .collector import DEFINITION as COLLECTOR

bp = Blueprint("copilot_adoption", __name__)


@bp.route("/")
def home():
    return redirect(url_for("portal.report", module="copilot_adoption",
                            key="adoption_trend"))


def setup(app) -> None:
    collector_registry.register(COLLECTOR)
    for definition in reports.DEFINITIONS:
        report_registry.register(definition)

    db = app.config["DATABASE"]
    scheduler = app.config["SCHEDULER"]
    collector_service = app.config.get("COLLECTOR_SERVICE")

    if collector_service:
        def collect() -> str:
            results = collector_service.run_with_relook(COLLECTOR)
            return f"Collected {sum(r['rows'] for r in results)} rows across " \
                   f"{len(results)} period(s)"

        scheduler.register(JobDefinition(
            name="copilot_adoption.collect",
            job_type="collection",
            func=collect,
            interval_minutes=24 * 60,
        ))

    scheduler.register(JobDefinition(
        name="copilot_adoption.aggregate",
        job_type="aggregation",
        func=lambda: aggregation.rebuild(db),
        interval_minutes=24 * 60,
        depends_on=("copilot_adoption.collect",),
    ))


MODULE = ModuleDefinition(
    key="copilot_adoption",
    title="Copilot Adoption",
    description="Microsoft 365 Copilot licensing, activity and adoption trends.",
    blueprint=bp,
    order=10,
    setup=setup,
)
