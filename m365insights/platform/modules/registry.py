"""Module registration.

ADR-0001: each report domain is implemented as a module rather than a separate
application. ADR-0002 maps that model onto Flask Blueprints.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable

log = logging.getLogger(__name__)


@dataclass
class ModuleDefinition:
    key: str
    title: str
    description: str
    blueprint: Any
    icon: str = "bar-chart"
    order: int = 100
    # Called at startup with the app context to register collectors, reports
    # and scheduled jobs.
    setup: Callable[[Any], None] | None = None


class ModuleRegistry:
    def __init__(self) -> None:
        self._items: dict[str, ModuleDefinition] = {}

    def register(self, module: ModuleDefinition) -> None:
        if module.key in self._items:
            raise ValueError(f"Module already registered: {module.key}")
        self._items[module.key] = module

    def all(self) -> list[ModuleDefinition]:
        return sorted(self._items.values(), key=lambda m: (m.order, m.title))

    def get(self, key: str) -> ModuleDefinition:
        return self._items[key]


registry = ModuleRegistry()


def discover(app) -> None:
    """Import and register every module package under m365insights.modules."""
    import importlib
    import pkgutil

    from m365insights import modules as modules_pkg

    for info in pkgutil.iter_modules(modules_pkg.__path__):
        try:
            mod = importlib.import_module(f"m365insights.modules.{info.name}.module")
        except ModuleNotFoundError:
            log.warning("Module package %s has no module.py; skipped", info.name)
            continue
        definition = getattr(mod, "MODULE", None)
        if definition is None:
            log.warning("Module %s defines no MODULE; skipped", info.name)
            continue
        registry.register(definition)
        app.register_blueprint(definition.blueprint, url_prefix=f"/modules/{definition.key}")
        if definition.setup:
            definition.setup(app)
        log.info("Registered module: %s", definition.key)
