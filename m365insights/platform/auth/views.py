"""Portal sign-in routes (ADR-0004 Identity 1)."""
from __future__ import annotations

from flask import (Blueprint, current_app, redirect, render_template, request,
                   session, url_for)

from .roles import Role, RoleResolver

bp = Blueprint("auth", __name__)


@bp.route("/login")
def login():
    config = current_app.config["APP_CONFIG"]

    # ADR-0007: with open access there is nothing to sign in to. The route stays
    # registered so templates and the role decorator can still resolve it.
    if config.open_access:
        return redirect(url_for("portal.index"))

    # Fail here with something readable rather than sending an incomplete
    # request to Microsoft, which answers with an opaque AADSTS code.
    if not config.demo_mode:
        missing = []
        if not config.tenant_id:
            missing.append("TENANT_ID")
        if not config.portal_client_id:
            missing.append("PORTAL_CLIENT_ID")
        if not config.portal_client_secret:
            missing.append("PORTAL_CLIENT_SECRET")
        if not config.redirect_uri:
            missing.append("REDIRECT_URI")
        if missing:
            return render_template("signin_error.html", missing=missing), 500

    if config.demo_mode:
        session["user"] = {"name": "Demo User", "email": "demo@localhost"}
        session["role"] = Role.ADMINISTRATOR.name
        return redirect(url_for("portal.index"))

    flow = current_app.config["PORTAL_IDENTITY"].begin_flow()
    session["auth_flow"] = flow
    return redirect(flow["auth_uri"])


@bp.route("/callback")
def callback():
    flow = session.pop("auth_flow", None)
    if not flow:
        # No stored flow means the session cookie did not come back with the
        # request. The usual cause is a host mismatch: cookies are not shared
        # between 127.0.0.1 and localhost even though both reach this server.
        return render_template(
            "signin_state_error.html",
            redirect_uri=current_app.config["APP_CONFIG"].redirect_uri,
            seen_host=request.host,
        ), 400

    try:
        claims = current_app.config["PORTAL_IDENTITY"].redeem_flow(
            flow, request.args.to_dict()
        )
    except ValueError:
        # MSAL raises this when the response does not match the stored flow,
        # typically a stale or replayed callback.
        return render_template(
            "signin_state_error.html", mismatch=True,
            redirect_uri=current_app.config["APP_CONFIG"].redirect_uri,
            seen_host=request.host,
        ), 400

    config = current_app.config["APP_CONFIG"]
    resolver = RoleResolver(config.viewer_groups, config.analyst_groups,
                            config.admin_groups)

    groups = claims.get("groups", [])
    if not groups and claims.get("_claim_names", {}).get("groups"):
        # Entra omits the groups list when a user belongs to more than about
        # 200 groups, sending a pointer instead. Without this the user would
        # resolve to no role and be locked out. Configure group filtering on
        # the app registration to avoid the overage entirely.
        current_app.logger.warning(
            "Group claim overage for %s; role cannot be resolved from the token",
            claims.get("preferred_username"))

    role = resolver.resolve(groups)

    session["user"] = {
        "name": claims.get("name"),
        "email": claims.get("preferred_username"),
        "oid": claims.get("oid"),
    }
    session["role"] = role.name
    return redirect(url_for("portal.index"))


@bp.route("/logout")
def logout():
    # Under open access the session is re-established on the next request, so
    # clearing it would only produce a confusing no-op round trip.
    if current_app.config["APP_CONFIG"].open_access:
        return redirect(url_for("portal.index"))
    session.clear()
    return redirect(url_for("auth.login"))
