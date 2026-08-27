"""On-demand send and subscription management routes."""
from __future__ import annotations

from flask import (Blueprint, current_app, flash, redirect, render_template,
                   request, session, url_for)

from ..auth.roles import Role, requires_role
from ..export.engine import FORMATS
from ..modules.registry import registry as module_registry
from ..reporting.definitions import registry as report_registry
from .mailer import parse_recipients, validate_recipients
from .service import CADENCES, DELIVERY_MODES

bp = Blueprint("distribution", __name__)

WEEKDAYS = [(0, "Monday"), (1, "Tuesday"), (2, "Wednesday"), (3, "Thursday"),
            (4, "Friday"), (5, "Saturday"), (6, "Sunday")]


def _role() -> Role:
    return Role.parse(session.get("role"))


def _actor_email() -> str:
    return (session.get("user") or {}).get("email") or ""


def _may_manage(subscription) -> bool:
    """Owners manage their own subscriptions; administrators manage any.

    Under open access (ADR-0007) there is no individual identity: every visitor
    presents as the same principal, so owner comparison cannot distinguish
    anyone and would instead strand subscriptions created under a different
    identity - including ones left behind by DEMO_MODE. Subscriptions are shared
    in that mode, so any Analyst may manage them.
    """
    if current_app.config["APP_CONFIG"].open_access:
        return True
    if _role() >= Role.ADMINISTRATOR:
        return True
    return subscription["owner_email"] == _actor_email()


@bp.route("/send/<module>/<key>", methods=["GET", "POST"])
@requires_role(Role.VIEWER)
def send_now(module: str, key: str):
    """Send a report on demand to addresses entered by the user."""
    try:
        definition = report_registry.get(f"{module}.{key}")
    except KeyError:
        return redirect(url_for("portal.index"))

    service = current_app.config.get("DISTRIBUTION_SERVICE")
    if service is None:
        flash("Email delivery is not configured. See the Health page.", "warning")
        return redirect(url_for("portal.report", module=module, key=key))

    if request.method == "POST":
        recipients = request.form.get("recipients", "")
        fmt = request.form.get("format", "pdf")
        note = request.form.get("note", "").strip()
        period = request.form.get("period") or None

        if fmt not in FORMATS:
            flash("Unsupported format.", "danger")
        else:
            result = service.send_report(
                definition.name, recipients, fmt,
                actor_role=_role(), actor_email=_actor_email(),
                period=period, trigger_type="on_demand", note=note,
            )
            if result.ok:
                flash(f"Report sent to {len(result.recipients)} recipient(s).",
                      "success")
                return redirect(url_for("portal.report", module=module, key=key))
            flash(result.detail, "danger")

    return render_template(
        "send_report.html", role=_role(), modules=module_registry.all(),
        definition=definition, formats=FORMATS,
        allowed_domains=service.allowed_domains,
        blocked=service.check_permitted(definition, _role(), _role()),
        breadcrumbs=[
            ("Portal Home", url_for("portal.index")),
            (definition.title, url_for("portal.report", module=definition.module,
                                       key=definition.key)),
            ("Email this report", None),
        ],
    )


@bp.route("/subscriptions")
@requires_role(Role.ANALYST)
def subscriptions():
    service = current_app.config.get("DISTRIBUTION_SERVICE")
    items = service.subscriptions.all() if service else []
    return render_template(
        "subscriptions.html", role=_role(), modules=module_registry.all(),
        subscriptions=items, reports=report_registry.for_role(_role()),
        cadences=CADENCES, formats=FORMATS, weekdays=WEEKDAYS,
        delivery_modes=DELIVERY_MODES,
        configured=service is not None,
        recent=service.log.recent(25) if service else [],
        breadcrumbs=[
            ("Portal Home", url_for("portal.index")),
            ("Scheduled Reports", None),
        ],
    )


@bp.route("/subscriptions/create", methods=["POST"])
@requires_role(Role.ANALYST)
def create_subscription():
    service = current_app.config["DISTRIBUTION_SERVICE"]
    form = request.form

    report_name = form.get("report_name", "")
    try:
        definition = report_registry.get(report_name)
    except KeyError:
        flash("Unknown report.", "danger")
        return redirect(url_for("distribution.subscriptions"))

    recipients = parse_recipients(form.get("recipients", ""))
    problems = validate_recipients(recipients, service.allowed_domains)
    problems += service.check_permitted(definition, _role(), _role())
    if form.get("cadence") not in CADENCES:
        problems.append("Invalid cadence.")

    if problems:
        for problem in problems:
            flash(problem, "danger")
        return redirect(url_for("distribution.subscriptions"))

    service.subscriptions.create(
        report_name=report_name,
        recipients=", ".join(recipients),
        export_format=form.get("format", "pdf"),
        delivery_mode=form.get("delivery_mode", "attachment"),
        cadence=form.get("cadence", "weekly"),
        hour_local=int(form.get("hour_local", 7)),
        day_of_week=int(form["day_of_week"]) if form.get("day_of_week") else None,
        day_of_month=int(form["day_of_month"]) if form.get("day_of_month") else None,
        owner_email=_actor_email(),
        owner_name=(session.get("user") or {}).get("name"),
        # A subscription can never send at a higher role than its owner.
        send_as_role=_role().name,
        enabled=1,
    )
    flash("Subscription created.", "success")
    return redirect(url_for("distribution.subscriptions"))


@bp.route("/subscriptions/<int:subscription_id>/<action>", methods=["POST"])
@requires_role(Role.ANALYST)
def subscription_action(subscription_id: int, action: str):
    service = current_app.config["DISTRIBUTION_SERVICE"]
    subscription = service.subscriptions.get(subscription_id)
    if not subscription:
        flash("Subscription not found.", "danger")
        return redirect(url_for("distribution.subscriptions"))

    if not _may_manage(subscription):
        flash("Only the owner or an administrator can change this subscription.",
              "danger")
        return redirect(url_for("distribution.subscriptions"))

    if action == "enable":
        service.subscriptions.set_enabled(subscription_id, True)
        flash("Subscription enabled.", "success")
    elif action == "disable":
        service.subscriptions.set_enabled(subscription_id, False)
        flash("Subscription paused.", "success")
    elif action == "delete":
        service.subscriptions.delete(subscription_id)
        flash("Subscription deleted.", "success")
    elif action == "test":
        result = service.send_report(
            subscription["report_name"], subscription["recipients"],
            subscription["export_format"],
            actor_role=Role.parse(subscription["send_as_role"]),
            actor_email=_actor_email(), subscription_id=subscription_id,
            trigger_type="test", delivery_mode=subscription["delivery_mode"],
            note="This is a test send triggered from the portal.",
        )
        flash(result.detail, "success" if result.ok else "danger")

    return redirect(url_for("distribution.subscriptions"))
