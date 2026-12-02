"""Shared collection service.

Modules declare *what* to collect via a CollectorDefinition. The platform owns
*how* it is collected, retried and persisted (ADR-0003).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Sequence

from ..storage.db import Database
from ..storage.repositories import RunRepository, SnapshotRepository, utcnow

log = logging.getLogger(__name__)

# Concealed identifiers returned when tenant report privacy settings are on.
_PSEUDONYM_HINTS = ("hidden", "redacted")


@dataclass(frozen=True)
class CollectorDefinition:
    """The ADR-0003 collection contract."""
    module: str
    dataset: str
    graph_endpoint: str
    graph_version: str
    permissions: tuple[str, ...]
    period: str
    schedule: str
    key_fields: tuple[str, ...]
    retention: str
    table: str
    columns: tuple[str, ...]
    parser: Callable[[Any], list[dict]]
    # ADR-0003 restatement handling: re-collect and overwrite a trailing window
    # rather than treating the first observation of a period as final.
    relook_days: int = 7
    # Optional alternative read. The default - and the case for the usage
    # report collectors - is a CSV report fetch. A fetcher is for datasets that
    # need a different shape of read, such as paged directory JSON.
    #
    # It receives the shared Graph client and returns the raw payload for the
    # parser. Modules still never construct their own Graph access; the
    # client is handed to them (ADR-0003).
    #
    # A fetcher that declares a second parameter also receives the period
    # being collected (YYYY-MM-DD). Day-keyed datasets such as Teams call
    # records need it to ask Graph for that day; fetchers that take only the
    # client are called exactly as before.
    fetcher: Callable[..., Any] | None = None

    @property
    def name(self) -> str:
        return f"{self.module}.{self.dataset}"


class CollectorRegistry:
    def __init__(self) -> None:
        self._items: dict[str, CollectorDefinition] = {}

    def register(self, definition: CollectorDefinition) -> None:
        if definition.name in self._items:
            raise ValueError(f"Collector already registered: {definition.name}")
        self._items[definition.name] = definition

    def all(self) -> list[CollectorDefinition]:
        return list(self._items.values())

    def get(self, name: str) -> CollectorDefinition:
        return self._items[name]

    def required_permissions(self) -> set[str]:
        """Every permission must be justified by a registered collector (ADR-0004)."""
        return {p for d in self._items.values() for p in d.permissions}


registry = CollectorRegistry()


def looks_pseudonymized(rows: Sequence[dict]) -> bool:
    """Detect tenant-concealed identifiers so a privacy setting is never
    mistaken for a data quality defect (ADR-0003)."""
    for row in rows[:50]:
        value = str(row.get("user_principal_name") or row.get("display_name") or "")
        low = value.lower()
        if any(h in low for h in _PSEUDONYM_HINTS):
            return True
        # Report API pseudonyms are opaque fixed-length tokens with no '@'.
        if value and "@" not in value and len(value) >= 32:
            return True
    return False


class CollectorService:
    """Runs collector definitions. Owns auth, paging, retry, idempotency."""

    def __init__(self, db: Database, client_factory: Callable[[str], Any]) -> None:
        self.db = db
        self.runs = RunRepository(db)
        self._client_factory = client_factory

    def run(self, definition: CollectorDefinition, period: str | None = None) -> dict:
        target_period = period or _default_period()
        run_id = self.runs.start(
            definition.module, definition.dataset, definition.graph_endpoint,
            definition.graph_version, target_period,
        )
        try:
            client = self._client_factory(definition.graph_version)
            if definition.fetcher is not None:
                raw = _call_fetcher(definition.fetcher, client, target_period)
            else:
                raw = client.get_report_csv(definition.graph_endpoint)
            rows = definition.parser(raw)

            # Microsoft 365 usage reports carry their own refresh date, which
            # is the date the data actually describes. Prefer it over the
            # requested date so a period is keyed by the data it contains
            # rather than by when collection happened to run.
            reported = _reported_period(rows)
            if reported:
                target_period = reported

            collected = utcnow()
            for row in rows:
                row["reporting_period"] = target_period
                row["collected_utc"] = collected
                row["run_id"] = run_id

            pseudo = looks_pseudonymized(rows)
            snapshots = SnapshotRepository(self.db, definition.table)
            count = snapshots.replace_period(target_period, rows, definition.columns)

            self.runs.finish(run_id, "success", row_count=count, pseudonymized=pseudo)
            log.info("Collected %s rows for %s (%s)", count, definition.name, target_period)
            return {"run_id": run_id, "rows": count, "period": target_period,
                    "pseudonymized": pseudo}
        except Exception as exc:
            self.runs.finish(run_id, "failed", error=str(exc))
            log.exception("Collection failed for %s", definition.name)
            raise

    def run_with_relook(self, definition: CollectorDefinition) -> list[dict]:
        """Collect today plus the trailing re-look window, overwriting prior
        observations of those periods (ADR-0003 restatement handling)."""
        results = []
        today = date.today()
        for offset in range(definition.relook_days + 1):
            target = (today - timedelta(days=offset)).isoformat()
            results.append(self.run(definition, period=target))
        return results


def _call_fetcher(fetcher: Callable[..., Any], client: Any, period: str) -> Any:
    """Call a fetcher with the period when it asks for one."""
    import inspect

    try:
        parameters = inspect.signature(fetcher).parameters
    except (TypeError, ValueError):
        return fetcher(client)
    if len(parameters) >= 2:
        return fetcher(client, period)
    return fetcher(client)


def _reported_period(rows: Sequence[dict]) -> str | None:
    """The report refresh date from the data, if the dataset carries one."""
    for row in rows[:20]:
        value = row.get("report_refresh_date")
        if value:
            return str(value)[:10]
    return None


def _default_period() -> str:
    """Microsoft reporting data publishes on a lag; default to yesterday."""
    return (date.today() - timedelta(days=1)).isoformat()
