"""Mailbox Health module.

The second module, and the first that is not Copilot: it contributes a
collector definition, two report definitions and one scheduled job, and writes
no paging, retry, template or export code of its own (ADR-0001).

It needs no new Graph permission. getMailboxUsageDetail is covered by the
Reports.Read.All the collection identity already holds, so adding this module
requires no further admin consent (ADR-0004).
"""
from __future__ import annotations

from flask import Blueprint

from m365insights.platform.graph.collector import registry as collector_registry
from m365insights.platform.modules.registry import ModuleDefinition
from m365insights.platform.reporting.definitions import registry as report_registry
from m365insights.platform.scheduler.scheduler import JobDefinition

from . import reports
from .collector import DEFINITION as COLLECTOR

bp = Blueprint("mailbox_health", __name__)


@bp.route("/")
def home():
    """The module landing page.

    Deliberately not a redirect to the first report: that would make the module
    an alias for one of its reports and leave the breadcrumb's "Back to Mailbox
    Health" link pointing at the page the user is already on.
    """
    from m365insights.platform.reporting.views import render_module_home

    return render_module_home("mailbox_health")


def setup(app) -> None:
    collector_registry.register(COLLECTOR)
    for definition in reports.DEFINITIONS:
        report_registry.register(definition)

    scheduler = app.config["SCHEDULER"]
    collector_service = app.config.get("COLLECTOR_SERVICE")

    if collector_service:
        def collect() -> str:
            results = collector_service.run_with_relook(COLLECTOR)
            return f"Collected {sum(r['rows'] for r in results)} mailbox row(s)"

        scheduler.register(JobDefinition(
            name="mailbox_health.collect",
            job_type="collection",
            func=collect,
            interval_minutes=24 * 60,
        ))

    # No aggregation job: the reports derive gigabytes and percentages at read
    # time from the stored byte values, so there is no derived table to rebuild.


MODULE = ModuleDefinition(
    key="mailbox_health",
    title="Mailbox Health",
    description="Exchange Online mailbox size, quota and utilisation.",
    blueprint=bp,
    order=20,
    setup=setup,
)
