"""Scheduler overlap prevention and run recording (ADR-0006)."""
import pytest

from m365insights.platform.scheduler.scheduler import JobDefinition, Scheduler


def test_job_records_success(db):
    scheduler = Scheduler(db)
    scheduler.register(JobDefinition("j1", "collection", lambda: "done", 60))
    result = scheduler.run_job("j1")
    assert result["outcome"] == "success"
    assert scheduler.runs.recent()[0]["detail"] == "done"


def test_job_failure_is_recorded_not_raised(db):
    scheduler = Scheduler(db)

    def boom():
        raise RuntimeError("graph exploded")

    scheduler.register(JobDefinition("j2", "collection", boom, 60))
    result = scheduler.run_job("j2")
    assert result["outcome"] == "failed"
    assert scheduler.runs.recent()[0]["outcome"] == "failed"


def test_overlap_is_prevented(db):
    scheduler = Scheduler(db)
    seen = []

    def reentrant():
        # Simulate a second tick firing while this job is still running.
        seen.append(scheduler.run_job("j3"))
        return "outer"

    scheduler.register(JobDefinition("j3", "collection", reentrant, 60))
    scheduler.run_job("j3")
    assert seen[0]["outcome"] == "skipped_overlap"


def test_unknown_job_type_rejected():
    with pytest.raises(ValueError):
        JobDefinition("j", "not_a_type", lambda: None, 60)


def test_never_run_job_is_due(db):
    from datetime import datetime
    scheduler = Scheduler(db)
    job = JobDefinition("j4", "aggregation", lambda: None, 1440)
    scheduler.register(job)
    assert scheduler.due(job, datetime.utcnow()) is True


def test_tick_orders_collection_before_distribution(db):
    scheduler = Scheduler(db)
    order = []
    scheduler.register(JobDefinition("dist", "distribution",
                                     lambda: order.append("dist"), 60))
    scheduler.register(JobDefinition("coll", "collection",
                                     lambda: order.append("coll"), 60))
    scheduler.register(JobDefinition("agg", "aggregation",
                                     lambda: order.append("agg"), 60))
    scheduler.tick()
    assert order == ["coll", "agg", "dist"]
