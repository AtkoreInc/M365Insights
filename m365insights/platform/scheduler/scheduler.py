"""The single platform scheduler.

ADR-0006: modules register job definitions; they do not start their own timers,
threads or background loops. Overlap prevention is required, not optional,
given the single-writer constraint in ADR-0005.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from ..storage.db import Database
from ..storage.repositories import JobRunRepository

log = logging.getLogger(__name__)

JOB_TYPES = ("collection", "aggregation", "distribution", "maintenance")


@dataclass
class JobDefinition:
    name: str
    job_type: str
    func: Callable[[], str | None]
    interval_minutes: int
    # ADR-0006: if the platform was unavailable at the scheduled time, the job
    # runs on next startup rather than being skipped, bounded by this window.
    max_catchup_minutes: int = 24 * 60
    depends_on: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.job_type not in JOB_TYPES:
            raise ValueError(f"Unknown job type: {self.job_type}")


class Scheduler:
    """In-process scheduler, consistent with the Phase 1 posture of ADR-0005.

    If the platform later scales to multiple instances this must move to a
    single designated instance or an external trigger - two schedulers against
    one store would violate the overlap and single-writer constraints.
    """

    def __init__(self, db: Database, tick_seconds: int = 60) -> None:
        self.db = db
        self.jobs: dict[str, JobDefinition] = {}
        self.runs = JobRunRepository(db)
        self._last_run: dict[str, datetime] = {}
        self._tick = tick_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._local_locks: dict[str, threading.Lock] = {}

    def register(self, job: JobDefinition) -> None:
        if job.name in self.jobs:
            raise ValueError(f"Job already registered: {job.name}")
        self.jobs[job.name] = job
        self._local_locks[job.name] = threading.Lock()

    def due(self, job: JobDefinition, now: datetime) -> bool:
        last = self._last_run.get(job.name)
        if last is None:
            last = self._last_finished(job.name)
        if last is None:
            return True  # never run - catch up on startup
        return now - last >= timedelta(minutes=job.interval_minutes)

    def _last_finished(self, job_name: str) -> datetime | None:
        row = self.db.query_one(
            "SELECT finished_utc FROM job_run WHERE job_name = ?"
            " AND outcome = 'success' ORDER BY id DESC LIMIT 1",
            (job_name,),
        )
        if not row or not row["finished_utc"]:
            return None
        try:
            return datetime.strptime(row["finished_utc"], "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return None

    def run_job(self, name: str) -> dict:
        """Execute one job with overlap prevention and run recording."""
        job = self.jobs[name]
        lock = self._local_locks[name]

        # Overlap prevention: a job instance will not start while a prior
        # instance of the same job is still running.
        if not lock.acquire(blocking=False):
            log.warning("Job %s already running; skipping this tick", name)
            return {"job": name, "outcome": "skipped_overlap"}

        try:
            if self.runs.is_running(name):
                log.warning("Job %s marked running in store; skipping", name)
                return {"job": name, "outcome": "skipped_overlap"}

            job_id = self.runs.start(name, job.job_type)
            try:
                detail = job.func()
                self.runs.finish(job_id, "success", detail)
                self._last_run[name] = datetime.utcnow()
                return {"job": name, "outcome": "success", "detail": detail}
            except Exception as exc:
                self.runs.finish(job_id, "failed", str(exc))
                log.exception("Job %s failed", name)
                return {"job": name, "outcome": "failed", "detail": str(exc)}
        finally:
            lock.release()

    def tick(self) -> list[dict]:
        results = []
        now = datetime.utcnow()
        # Ordering: run collection and aggregation before distribution.
        order = {"collection": 0, "aggregation": 1, "distribution": 2, "maintenance": 3}
        for job in sorted(self.jobs.values(), key=lambda j: order[j.job_type]):
            if self.due(job, now):
                results.append(self.run_job(job.name))
        return results

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return

        def _loop():
            log.info("Scheduler started with %s job(s)", len(self.jobs))
            while not self._stop.wait(self._tick):
                try:
                    self.tick()
                except Exception:
                    log.exception("Scheduler tick failed")

        self._thread = threading.Thread(target=_loop, name="m365insights-scheduler",
                                        daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
