"""Reporting engine, role enforcement and export engine."""
import pytest

from m365insights.modules.copilot_adoption import aggregation, reports
from m365insights.modules.copilot_adoption.collector import COLUMNS, TABLE
from m365insights.platform.auth.roles import Role, RoleResolver
from m365insights.platform.export.engine import export
from m365insights.platform.reporting.definitions import ReportDefinition
from m365insights.platform.reporting.engine import ReportEngine
from m365insights.platform.storage.repositories import (RunRepository,
                                                        SnapshotRepository)


@pytest.fixture()
def populated(db):
    runs = RunRepository(db)
    snapshots = SnapshotRepository(db, TABLE)
    for period, active_count in (("2026-08-01", 2), ("2026-08-02", 4)):
        run_id = runs.start("copilot_adoption", "copilot_user_activity",
                            "ep", "beta", period)
        rows = []
        for i in range(10):
            row = {c: None for c in COLUMNS}
            row.update({
                "reporting_period": period, "collected_utc": "2026-08-24T00:00:00Z",
                "run_id": run_id, "user_key": f"u{i}@x.com",
                "user_principal_name": f"u{i}@x.com", "display_name": f"User {i}",
                "is_licensed": 1, "is_active": 1 if i < active_count else 0,
                "teams_last_activity_date": period if i < active_count else None,
            })
            rows.append(row)
        snapshots.replace_period(period, rows, COLUMNS)
        runs.finish(run_id, "success", row_count=len(rows))
    aggregation.rebuild(db)
    return db


def test_aggregation_computes_adoption_rate(populated):
    rows = populated.query(
        "SELECT * FROM copilot_adoption_daily ORDER BY reporting_period")
    assert len(rows) == 2
    assert rows[0]["active_users"] == 2 and rows[0]["licensed_users"] == 10
    assert rows[0]["adoption_rate"] == pytest.approx(0.2)
    assert rows[1]["adoption_rate"] == pytest.approx(0.4)


def test_aggregation_is_reproducible(populated):
    before = populated.query("SELECT * FROM copilot_adoption_daily")
    aggregation.rebuild(populated)
    after = populated.query("SELECT * FROM copilot_adoption_daily")
    assert len(before) == len(after)


def test_kpis_include_prior_period_comparison(populated):
    payload = reports.load_adoption_trend(populated, None)
    kpis = {k["key"]: k for k in payload["kpis"]}
    assert kpis["active_users"]["value"] == 4
    assert kpis["active_users"]["delta"] == 100.0


def test_viewer_cannot_render_analyst_report(populated):
    engine = ReportEngine(populated)
    detail = next(d for d in reports.DEFINITIONS if d.key == "user_detail")
    assert detail.minimum_role is Role.ANALYST
    with pytest.raises(PermissionError):
        engine.render(detail, Role.VIEWER)
    payload = engine.render(detail, Role.ANALYST)
    assert len(payload["rows"]) == 10


def test_freshness_marks_recent_period_provisional(populated):
    from datetime import date
    engine = ReportEngine(populated, relook_days=7)
    definition = next(d for d in reports.DEFINITIONS if d.key == "adoption_trend")
    payload = engine.render(definition, Role.VIEWER)
    freshness = payload["freshness"]
    old = engine.freshness(definition, "2020-01-01")
    recent = engine.freshness(definition, date.today().isoformat())
    assert recent.provisional is True
    assert old.provisional is False


def test_unsupported_visualization_rejected():
    with pytest.raises(ValueError):
        ReportDefinition(module="m", key="k", title="t", description="d",
                         visualization="pie_chart_3d", loader=lambda *a: {})


def test_role_resolver_picks_highest_role():
    resolver = RoleResolver(viewer_groups=["g-view"], analyst_groups=["g-analyst"],
                            admin_groups=["g-admin"])
    assert resolver.resolve(["g-view", "g-admin"]) is Role.ADMINISTRATOR
    assert resolver.resolve(["g-view"]) is Role.VIEWER
    assert resolver.resolve([]) is Role.NONE
    assert resolver.resolve(["unknown"]) is Role.NONE


@pytest.mark.parametrize("fmt,magic", [
    ("csv", b"Report"), ("xlsx", b"PK"), ("pdf", b"%PDF"),
])
def test_exports_produce_valid_files(populated, fmt, magic):
    engine = ReportEngine(populated)
    definition = next(d for d in reports.DEFINITIONS if d.key == "adoption_trend")
    payload = engine.render(definition, Role.VIEWER)
    content, filename, mimetype = export(payload, fmt)
    # Strip the UTF-8 BOM that CSV carries for Excel BEFORE looking at the
    # first bytes; slicing first leaves only part of the magic string.
    assert content.removeprefix(b"\xef\xbb\xbf").startswith(magic)
    assert filename.endswith(f".{fmt}")
    assert len(content) > 100


def test_export_header_block_is_self_describing(populated):
    engine = ReportEngine(populated)
    definition = next(d for d in reports.DEFINITIONS if d.key == "adoption_trend")
    payload = engine.render(definition, Role.VIEWER)
    text = export(payload, "csv")[0].decode("utf-8-sig")
    assert "Reporting period" in text and "Data collected" in text
    assert "Generated" in text and definition.title in text


def test_unknown_export_format_rejected(populated):
    engine = ReportEngine(populated)
    definition = reports.DEFINITIONS[0]
    payload = engine.render(definition, Role.VIEWER)
    with pytest.raises(ValueError):
        export(payload, "docx")
