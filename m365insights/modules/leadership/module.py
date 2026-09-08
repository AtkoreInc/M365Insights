"""Leadership Adoption module.

Rolls Copilot adoption up the executive leadership hierarchy (ADR-0001 modular
framework, ADR-0006 reporting).

The hierarchy comes from the per-leader "Full Team Employees Only" dynamic
groups: membership is authoritative and self-updating, and the structure is
derived from set containment rather than matching display names.

The group membership also defines the reported population, which is why no
person-detection heuristics are needed - service accounts, room mailboxes and
people without a mailbox are simply not members.

The hierarchy itself is collected here; the usage figures come from the Copilot
Adoption module's existing data. The two are joined at read time on the user's
UPN rather than duplicated, so there is one source of truth for adoption and
this module only adds the org structure.
"""
from __future__ import annotations

import logging

from flask import Blueprint

from m365insights.platform.graph.collector import registry as collector_registry
from m365insights.platform.modules.registry import ModuleDefinition
from m365insights.platform.reporting.definitions import registry as report_registry
from m365insights.platform.scheduler.scheduler import JobDefinition

from . import reports
from .groups import DEFINITION as COLLECTOR

log = logging.getLogger(__name__)

bp = Blueprint("leadership", __name__)


@bp.route("/")
def home():
    """The module landing page.

    Deliberately not a redirect to the first report: that would make the module
    an alias for one of its reports and leave the breadcrumb's "Back to
    Leadership" link pointing at the page the user is already on.
    """
    from m365insights.platform.reporting.views import render_module_home

    return render_module_home("leadership")


def setup(app) -> None:
    collector_registry.register(COLLECTOR)
    for definition in reports.DEFINITIONS:
        report_registry.register(definition)

    scheduler = app.config["SCHEDULER"]
    collector_service = app.config.get("COLLECTOR_SERVICE")

    if collector_service:
        def collect() -> str:
            results = collector_service.run_with_relook(COLLECTOR)
            return f"Collected {sum(r['rows'] for r in results)} directory row(s)"

        scheduler.register(JobDefinition(
            name="leadership.collect",
            job_type="collection",
            func=collect,
            # Org structure changes far more slowly than usage, but daily keeps
            # it aligned with the Copilot collection it is joined against.
            interval_minutes=24 * 60,
        ))

    # No aggregation job: the rollup is computed at read time from the
    # collected rows, so there is no derived table to rebuild.


MODULE = ModuleDefinition(
    key="leadership",
    title="Leadership",
    description="Copilot adoption rolled up by executive leadership hierarchy.",
    blueprint=bp,
    order=15,
    setup=setup,
)
