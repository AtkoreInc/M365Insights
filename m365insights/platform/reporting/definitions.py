"""Report definitions, not report code.

ADR-0006: a module declares a report - its dataset, dimensions, measures,
default period and visualization type. The engine renders it. Modules do not
write page templates, chart initialization or export handlers.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ..auth.roles import Role

# ADR-0006: a fixed set of visualization types. A module needing something
# outside this set extends the shared set for everyone.
VISUALIZATIONS = ("trend_line", "bar", "stacked_bar", "donut", "kpi", "table")


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    kind: str = "text"  # text | number | percent | date
    # Optional drill-down: renders this cell as a link to another report in the
    # same module, passing the value of `drill_key` as the `leader` parameter.
    # The link is shown only to roles that may view the target report, so a
    # Viewer is never offered a link that would answer 403.
    drill_to: str | None = None
    drill_key: str | None = None


@dataclass(frozen=True)
class KpiTile:
    """KPI tiles are first-class: current value, prior-period comparison,
    and trend direction (ADR-0006)."""
    key: str
    label: str
    kind: str = "number"
    higher_is_better: bool = True


@dataclass(frozen=True)
class ReportDefinition:
    module: str
    key: str
    title: str
    description: str
    visualization: str
    # Callable receiving (db, period) and returning the report payload.
    loader: Callable[..., dict[str, Any]]
    columns: tuple[Column, ...] = ()
    kpis: tuple[KpiTile, ...] = ()
    # ADR-0004: report definitions declare the minimum role; the engine
    # enforces it. Authorization is never left to module templates.
    minimum_role: Role = Role.VIEWER
    exportable: bool = True
    # Reachable by link but not listed as a panel. Used for drill-down targets,
    # which are empty and confusing when opened without a selection.
    hidden: bool = False

    def __post_init__(self) -> None:
        if self.visualization not in VISUALIZATIONS:
            raise ValueError(
                f"Unsupported visualization '{self.visualization}'. "
                f"Extend the shared set rather than adding a local one."
            )

    @property
    def name(self) -> str:
        return f"{self.module}.{self.key}"


class ReportRegistry:
    def __init__(self) -> None:
        self._items: dict[str, ReportDefinition] = {}

    def register(self, definition: ReportDefinition) -> None:
        if definition.name in self._items:
            raise ValueError(f"Report already registered: {definition.name}")
        self._items[definition.name] = definition

    def get(self, name: str) -> ReportDefinition:
        return self._items[name]

    def all(self) -> list[ReportDefinition]:
        return list(self._items.values())

    def for_role(self, role: Role) -> list[ReportDefinition]:
        """Listed reports available to a role.

        Hidden reports are drill-down targets: reachable by link, but empty and
        confusing if opened as a panel, so they are never listed.
        """
        return [d for d in self._items.values()
                if role >= d.minimum_role and not d.hidden]

    def for_module(self, module: str) -> list[ReportDefinition]:
        return [d for d in self._items.values()
                if d.module == module and not d.hidden]


registry = ReportRegistry()
