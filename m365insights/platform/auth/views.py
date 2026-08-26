"""Portal sign-in routes (ADR-0004 Identity 1)."""
from __future__ import annotations

import secrets

from flask import (Blueprint, current_app, redirect, render_template, request,
                   session, url_for)

from .roles import Role, RoleResolver

bp = Blueprint("auth", __name__)


@bp.route("/login")
def login():
    config = current_app.config["APP_CONFIG"]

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

    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    session["auth_state"] = state
    session["code_verifier"] = verifier
    return redirect(current_app.config["PORTAL_IDENTITY"].auth_url(state, verifier))


@bp.route("/callback")
def callback():
    expected_state = session.pop("auth_state", None)
    if expected_state is None:
        # No stored state means the session cookie did not come back with the
        # request. The usual cause is a host mismatch: the browser holds the
        # cookie for the address it was opened on, and cookies are not shared
        # between 127.0.0.1 and localhost even though both reach this server.
        return render_template(
            "signin_state_error.html",
            redirect_uri=current_app.config["APP_CONFIG"].redirect_uri,
            seen_host=request.host,
        ), 400

    if request.args.get("state") != expected_state:
        return render_template(
            "signin_state_error.html", mismatch=True,
            redirect_uri=current_app.config["APP_CONFIG"].redirect_uri,
            seen_host=request.host,
        ), 400

    verifier = session.pop("code_verifier", "")
    claims = current_app.config["PORTAL_IDENTITY"].redeem(
        request.args.get("code", ""), verifier
    )

    config = current_app.config["APP_CONFIG"]
    resolver = RoleResolver(config.viewer_groups, config.analyst_groups,
                            config.admin_groups)
    role = resolver.resolve(claims.get("groups", []))

    session["user"] = {
        "name": claims.get("name"),
        "email": claims.get("preferred_username"),
        "oid": claims.get("oid"),
    }
    session["role"] = role.name
    return redirect(url_for("portal.index"))


@bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
