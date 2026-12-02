"""Run collections immediately, without waiting for the scheduler.

    python scripts/collect_now.py                      # every module
    python scripts/collect_now.py copilot_adoption     # one module
    python scripts/collect_now.py mailbox_health
    python scripts/collect_now.py copilot_adoption 2026-08-24   # one period

Collectors are discovered from the module packages rather than hard-coded, so a
new module is runnable here the moment it ships. Each module's aggregation step
runs afterwards if it has one.
"""
from __future__ import annotations

import importlib
import logging
import pkgutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from m365insights.app import _build_collection_identity  # noqa: E402
from m365insights.config import Config  # noqa: E402
from m365insights.platform.graph.client import GraphClient  # noqa: E402
from m365insights.platform.graph.collector import (  # noqa: E402
    CollectorDefinition, CollectorService)
from m365insights.platform.storage.db import Database  # noqa: E402


def discover_collectors() -> dict[str, list[CollectorDefinition]]:
    """Every CollectorDefinition declared by a module, keyed by module name.

    Imports only the collector submodule, so this works without a Flask
    application context.
    """
    from m365insights import modules as modules_package

    found: dict[str, list[CollectorDefinition]] = {}
    for info in pkgutil.iter_modules(modules_package.__path__):
        package = importlib.import_module(f"m365insights.modules.{info.name}")
        definitions: list[CollectorDefinition] = []
        seen: set[str] = set()

        # Scan every submodule rather than assuming the file is called
        # collector.py: a module may declare its collector anywhere (the
        # leadership module declares it in groups.py). Assuming the filename
        # silently skipped that module entirely.
        for sub in pkgutil.iter_modules(package.__path__):
            try:
                submodule = importlib.import_module(
                    f"m365insights.modules.{info.name}.{sub.name}")
            except Exception:  # noqa: BLE001 - a broken submodule must not
                continue      # hide the collectors declared elsewhere
            for value in vars(submodule).values():
                if isinstance(value, CollectorDefinition) and value.name not in seen:
                    seen.add(value.name)
                    definitions.append(value)

        if definitions:
            found[info.name] = definitions
    return found


def run_aggregation(module_name: str, db: Database) -> str | None:
    """Rebuild a module's derived tables, if it has any."""
    try:
        aggregation = importlib.import_module(
            f"m365insights.modules.{module_name}.aggregation")
    except ModuleNotFoundError:
        return None
    rebuild = getattr(aggregation, "rebuild", None)
    if not rebuild:
        return None
    return rebuild(db)


def main(module_filter: str | None = None, period: str | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO, stream=sys.stdout,
        format="%(asctime)s %(levelname)-7s %(message)s")

    config = Config()
    if not config.collection_configured:
        print("Graph collection is not configured. Set TENANT_ID, "
              "COLLECTION_CLIENT_ID and a credential in .env")
        return 1

    collectors = discover_collectors()

    # A module package with no discovered collector is almost always a bug -
    # a renamed submodule, or an import error - not a deliberate choice. Say so
    # rather than silently collecting nothing.
    import pkgutil

    from m365insights import modules as modules_package

    for info in pkgutil.iter_modules(modules_package.__path__):
        if info.name not in collectors:
            print(f"WARNING: module '{info.name}' declares no collector that "
                  f"could be imported; it will not be collected.")

    if module_filter:
        if module_filter not in collectors:
            print(f"Unknown module '{module_filter}'. Available: "
                  f"{', '.join(sorted(collectors)) or 'none'}")
            return 2
        collectors = {module_filter: collectors[module_filter]}

    db = Database(config.resolved_database_path)
    applied = db.migrate()
    if applied:
        print(f"Applied migration(s): {', '.join(applied)}")

    identity = _build_collection_identity(config)
    service = CollectorService(
        db, lambda version: GraphClient(identity.token, version=version))

    failures = 0
    for module_name, definitions in sorted(collectors.items()):
        print(f"\n=== {module_name} ===")
        collected_any = False

        for definition in definitions:
            # A module may say up front that there is nothing to collect yet
            # (Teams Voice before its first PowerShell export). That is a
            # skip, not a failure, and records no failed run.
            source = sys.modules.get(getattr(definition.fetcher, "__module__", ""))
            check = getattr(source, "skip_reason", None)
            reason = check() if callable(check) else None
            if reason:
                print(f"  {definition.dataset}: skipped - {reason}")
                continue
            try:
                if period:
                    results = [service.run(definition, period=period)]
                else:
                    results = service.run_with_relook(definition)
            except Exception as exc:
                # One module failing must not stop the others: a missing call
                # queue export should never block Copilot collection.
                print(f"  {definition.dataset}: FAILED - {exc}")
                failures += 1
                continue

            total = sum(r["rows"] for r in results)
            collected_any = True
            print(f"  {definition.dataset}: {total} row(s) across "
                  f"{len(results)} period(s)")
            if any(r.get("pseudonymized") for r in results):
                print("    note: user identifiers are concealed by tenant "
                      "privacy settings")

        if collected_any:
            detail = run_aggregation(module_name, db)
            if detail:
                print(f"  aggregation: {detail}")

    print(f"\nDatabase: {config.resolved_database_path}")
    if failures:
        print(f"{failures} collector(s) failed. See the messages above.")
    print("\nStart the portal to view the reports:  python run.py")
    return 1 if failures else 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:]]
    module_arg = args[0] if args and not args[0][:4].isdigit() else None
    period_arg = next((a for a in args if a[:4].isdigit()), None)
    raise SystemExit(main(module_arg, period_arg))
