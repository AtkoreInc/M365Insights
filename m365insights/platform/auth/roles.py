"""Role-based authorization.

ADR-0004: authentication establishes identity; it does not grant access to
data. Role membership is driven by Entra ID security group membership, not by
a list maintained inside the application.
"""
from __future__ import annotations

from enum import IntEnum
from functools import wraps
from typing import Callable


class Role(IntEnum):
    """Ordered so that a higher role satisfies a lower requirement."""
    NONE = 0
    VIEWER = 1
    ANALYST = 2
    ADMINISTRATOR = 3

    @classmethod
    def parse(cls, value: str | None) -> "Role":
        if not value:
            return cls.NONE
        try:
            return cls[value.strip().upper()]
        except KeyError:
            return cls.NONE


class RoleResolver:
    """Maps Entra ID group object IDs from the token to platform roles."""

    def __init__(self, viewer_groups: list[str], analyst_groups: list[str],
                 admin_groups: list[str]) -> None:
        self._map = [
            (set(admin_groups), Role.ADMINISTRATOR),
            (set(analyst_groups), Role.ANALYST),
            (set(viewer_groups), Role.VIEWER),
        ]

    def resolve(self, group_ids: list[str]) -> Role:
        groups = set(group_ids or [])
        for configured, role in self._map:
            if groups & configured:
                return role
        return Role.NONE


def requires_role(minimum: Role) -> Callable:
    """Route decorator. Every route requires an authenticated session by
    default; anonymous access is opt-in and used only for health endpoints."""
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            from flask import abort, redirect, session, url_for

            if not session.get("user"):
                return redirect(url_for("auth.login"))
            if Role.parse(session.get("role")) < minimum:
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return decorator
