"""The shared report shell and export routes.

ADR-0006: every report renders inside the same layout with the same period
selector and export actions. Modules do not write their own templates.
"""
from __future__ import annotations

from flask import (Blueprint, Response, abort, current_app, render_template,
                   request, session)

from ..auth.roles import Role, requires_role
from ..export.engine import FORMATS, export
from ..modules.registry import registry as module_registry
from ..storage.repositories import JobRunRepository, RunRepository
from .definitions import registry as report_registry

bp = Blueprint("portal", __name__)


def _role() -> Role:
    return Role.parse(session.get("role"))


@bp.route("/")
def index():
    """Root must answer 200 quickly: the deployment gateway health-checks it
    after every deploy, and a redirect to the sign-in page would fail that
    check. Unauthenticated callers get a landing page that exposes no data."""
    if not session.get("user"):
        return render_template("landing.html"), 200

    role = _role()
    if role < Role.VIEWER:
        return render_template("landing.html", denied=True), 200

    return render_template(
        "index.html",
        modules=module_registry.all(),
        reports=report_registry.for_role(role),
        role=role,
    )


@bp.route("/reports/<module>/<key>")
@requires_role(Role.VIEWER)
def report(module: str, key: str):
    try:
        definition = report_registry.get(f"{module}.{key}")
    except KeyError:
        abort(404)

    engine = current_app.config["REPORT_ENGINE"]
    try:
        payload = engine.render(definition, _role(), request.args.get("period"))
    except PermissionError:
        abort(403)

    return render_template("report.html", role=_role(),
                           modules=module_registry.all(), **payload)


@bp.route("/reports/<module>/<key>/export.<fmt>")
@requires_role(Role.VIEWER)
def report_export(module: str, key: str, fmt: str):
    if fmt not in FORMATS:
        abort(404)
    try:
        definition = report_registry.get(f"{module}.{key}")
    except KeyError:
        abort(404)
    if not definition.exportable:
        abort(404)

    engine = current_app.config["REPORT_ENGINE"]
    try:
        # Exports respect the requesting user's authorization: a Viewer cannot
        # export detail-level data they cannot view on screen (ADR-0006).
        payload = engine.render(definition, _role(), request.args.get("period"))
    except PermissionError:
        abort(403)

    content, filename, mimetype = export(payload, fmt)
    return Response(
        content, mimetype=mimetype,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@bp.route("/health")
@requires_role(Role.ADMINISTRATOR)
def health():
    """Collection health - a real deliverable that needs no Copilot data."""
    db = current_app.config["DATABASE"]
    scheduler = current_app.config.get("SCHEDULER")
    config = current_app.config["APP_CONFIG"]

    smtp = None
    mailer = current_app.config.get("MAILER")
    if mailer:
        ok, detail = mailer.verify()
        smtp = {
            "host": mailer.host, "port": mailer.port,
            "from_address": mailer.from_address,
            "domains": ", ".join(config.allowed_recipient_domains) or "any",
            "ok": ok, "detail": detail,
            "detail_email_allowed": config.allow_detail_email,
        }

    return render_template(
        "health.html",
        role=_role(),
        modules=module_registry.all(),
        runs=RunRepository(db).recent(25),
        jobs=JobRunRepository(db).recent(25),
        registered_jobs=list(scheduler.jobs.values()) if scheduler else [],
        problems=config.validate(),
        smtp=smtp,
    )


@bp.route("/healthz")
def healthz():
    """Anonymous liveness endpoint. The only opt-in anonymous route."""
    return {"status": "ok"}
