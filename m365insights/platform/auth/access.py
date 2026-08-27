"""Open access mode (ADR-0007).

The portal is published on the internal network only, behind a gateway that
does not terminate TLS. Entra ID rejects non-HTTPS redirect URIs for anything
other than localhost, so the delegated sign-in of ADR-0004 Identity 1 cannot
complete at `http://<server>:8080/apps/<slug>/`.

Rather than block the platform on a certificate, portal access is granted by
network reachability: every visitor is treated as an authorized user holding a
single configured role. Data collection (Identity 2) is untouched and still
runs unattended against Entra ID.

The trade-off is deliberate and recorded in ADR-0007: there is no user identity,
so there is no per-user audit trail of who viewed reporting data.
"""
from __future__ import annotations

import logging

from flask import session

from .roles import Role

log = logging.getLogger(__name__)

def install_open_access(app, role_name: str, label: str,
                        owner_email: str = "") -> Role:
    """Register a before_request hook that gives every request a session.

    `owner_email` is stamped on anything that records who acted - subscription
    ownership and the distribution audit log. With no user identity there is
    one shared principal, so a real monitored mailbox is used rather than an
    empty string, and every visitor can administer the shared schedules.

    Returns the resolved role so the caller can log or surface it.
    """
    role = Role.parse(role_name)
    if role is Role.NONE:
        log.error(
            "OPEN_ACCESS_ROLE '%s' is not a valid role; no visitor will have "
            "access. Expected VIEWER, ANALYST or ADMINISTRATOR.", role_name)

    @app.before_request
    def _grant_open_access():  # pragma: no cover - exercised via the client
        # Set unconditionally rather than only when absent, so a role change in
        # configuration takes effect on the next request instead of being
        # pinned by a stale session cookie.
        session["user"] = {"name": label, "email": owner_email,
                           "oid": None, "open_access": True}
        session["role"] = role.name

    log.warning(
        "AUTH_MODE=open: portal sign-in is disabled and every visitor is "
        "granted %s. Restrict network access to the portal (ADR-0007).",
        role.name)
    return role
