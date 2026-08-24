"""Storage layer: migrations and the ADR-0003 idempotency contract."""
from m365insights.platform.storage.repositories import (RunRepository,
                                                        SnapshotRepository)
from m365insights.modules.copilot_adoption.collector import COLUMNS, TABLE


def _row(period, run_id, key, active=1):
    row = {c: None for c in COLUMNS}
    row.update({"reporting_period": period, "collected_utc": "2026-08-24T00:00:00Z",
                "run_id": run_id, "user_key": key, "user_principal_name": key,
                "is_licensed": 1, "is_active": active})
    return row


def test_migrations_are_idempotent(db):
    assert db.migrate() == []  # already applied by the fixture


def test_replace_period_is_idempotent(db):
    runs = RunRepository(db)
    snapshots = SnapshotRepository(db, TABLE)
    run_id = runs.start("m", "d", "e", "beta", "2026-08-01")

    rows = [_row("2026-08-01", run_id, f"u{i}@x.com") for i in range(5)]
    snapshots.replace_period("2026-08-01", rows, COLUMNS)
    snapshots.replace_period("2026-08-01", rows, COLUMNS)

    count = db.query_one(f"SELECT COUNT(*) AS c FROM {TABLE}")["c"]
    assert count == 5, "re-running a period must replace, not append"


def test_restatement_overwrites_prior_observation(db):
    runs = RunRepository(db)
    snapshots = SnapshotRepository(db, TABLE)
    run_id = runs.start("m", "d", "e", "beta", "2026-08-01")

    snapshots.replace_period(
        "2026-08-01", [_row("2026-08-01", run_id, "u1@x.com", active=0)], COLUMNS)
    snapshots.replace_period(
        "2026-08-01", [_row("2026-08-01", run_id, "u1@x.com", active=1)], COLUMNS)

    row = db.query_one(f"SELECT is_active FROM {TABLE}")
    assert row["is_active"] == 1, "restated data must win"


def test_other_periods_are_untouched(db):
    runs = RunRepository(db)
    snapshots = SnapshotRepository(db, TABLE)
    run_id = runs.start("m", "d", "e", "beta", "p")
    snapshots.replace_period("2026-08-01", [_row("2026-08-01", run_id, "a@x.com")], COLUMNS)
    snapshots.replace_period("2026-08-02", [_row("2026-08-02", run_id, "a@x.com")], COLUMNS)
    snapshots.replace_period("2026-08-02", [_row("2026-08-02", run_id, "a@x.com")], COLUMNS)
    assert sorted(snapshots.periods()) == ["2026-08-01", "2026-08-02"]


def test_run_lifecycle_is_recorded(db):
    runs = RunRepository(db)
    run_id = runs.start("copilot_adoption", "copilot_user_activity", "ep", "beta", "p")
    runs.finish(run_id, "success", row_count=42)
    last = runs.last_successful("copilot_adoption", "copilot_user_activity")
    assert last["row_count"] == 42 and last["outcome"] == "success"


def test_failed_run_records_error(db):
    runs = RunRepository(db)
    run_id = runs.start("m", "d", "ep", "beta", "p")
    runs.finish(run_id, "failed", error="Graph 503")
    assert runs.recent()[0]["outcome"] == "failed"
    assert "503" in runs.recent()[0]["error_message"]
