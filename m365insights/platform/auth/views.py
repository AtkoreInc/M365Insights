"""Portal sign-in routes (ADR-0004 Identity 1)."""
from __future__ import annotations

import secrets

from flask import (Blueprint, current_app, redirect, request, session, url_for)

from .roles import Role, RoleResolver

bp = Blueprint("auth", __name__)


@bp.route("/login")
def login():
    config = current_app.config["APP_CONFIG"]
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
    if request.args.get("state") != session.pop("auth_state", None):
        return "Invalid authentication state", 400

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
