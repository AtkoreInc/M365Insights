"""The shared layer between stored data and every user-facing view."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..auth.roles import Role
from ..storage.db import Database
from ..storage.repositories import RunRepository
from .definitions import ReportDefinition


@dataclass
class Freshness:
    """ADR-0006: every report displays the period it covers and when that data
    was last collected. Recent periods are labelled provisional because
    Microsoft restates them (ADR-0003)."""
    reporting_period: str | None
    collected_utc: str | None
    provisional: bool
    pseudonymized: bool
    stale: bool


class ReportEngine:
    def __init__(self, db: Database, relook_days: int = 7) -> None:
        self.db = db
        self.runs = RunRepository(db)
        self.relook_days = relook_days

    def render(self, definition: ReportDefinition, role: Role,
               period: str | None = None, **options: Any) -> dict[str, Any]:
        """Render a report definition.

        Extra keyword options are passed through to loaders that accept them -
        a drill-down needs to know which leader was selected, for example.
        Loaders that do not declare the parameter are called without it, so a
        stray query string cannot break an unrelated report.
        """
        if role < definition.minimum_role:
            raise PermissionError(
                f"Role {role.name} cannot view report {definition.name}"
            )
        accepted = {}
        if options:
            import inspect

            parameters = inspect.signature(definition.loader).parameters
            accepted = {name: value for name, value in options.items()
                        if name in parameters and value is not None}
        payload = definition.loader(self.db, period, **accepted)
        payload["definition"] = definition
        payload["freshness"] = self.freshness(definition, payload.get("period"))
        return payload

    def freshness(self, definition: ReportDefinition, period: str | None) -> Freshness:
        from datetime import date, datetime, timedelta

        last_run = self.db.query_one(
            "SELECT finished_utc AS collected_utc, pseudonymized FROM collection_run"
            " WHERE module = ? AND outcome = 'success'"
            " ORDER BY id DESC LIMIT 1",
            (definition.module,),
        )
        collected = last_run["collected_utc"] if last_run else None
        pseudonymized = bool(last_run and last_run["pseudonymized"])

        provisional = False
        if period:
            try:
                age = (date.today() - date.fromisoformat(period)).days
                provisional = age <= self.relook_days
            except ValueError:
                provisional = False

        stale = True
        if collected:
            try:
                age_h = (datetime.utcnow() - datetime.strptime(
                    collected, "%Y-%m-%dT%H:%M:%SZ")).total_seconds() / 3600
                stale = age_h > 36
            except ValueError:
                stale = True

        return Freshness(period, collected, provisional, pseudonymized, stale)
