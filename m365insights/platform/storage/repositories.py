"""Repositories implementing the ADR-0003 / ADR-0005 snapshot contract."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

from .db import Database


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class RunRepository:
    """Every collection attempt is recorded. Silent failure is a defect."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def start(self, module: str, dataset: str, endpoint: str, version: str,
              period: str | None) -> int:
        with self.db.write() as conn:
            cur = conn.execute(
                "INSERT INTO collection_run (module, dataset, graph_endpoint,"
                " graph_version, period, started_utc, outcome)"
                " VALUES (?, ?, ?, ?, ?, ?, 'running')",
                (module, dataset, endpoint, version, period, utcnow()),
            )
            return int(cur.lastrowid)

    def finish(self, run_id: int, outcome: str, row_count: int = 0,
               pseudonymized: bool = False, error: str | None = None) -> None:
        with self.db.write() as conn:
            conn.execute(
                "UPDATE collection_run SET finished_utc = ?, outcome = ?,"
                " row_count = ?, pseudonymized = ?, error_message = ?"
                " WHERE id = ?",
                (utcnow(), outcome, row_count, 1 if pseudonymized else 0,
                 (error or "")[:2000] or None, run_id),
            )

    def recent(self, limit: int = 50) -> list[dict]:
        return self.db.query(
            "SELECT * FROM collection_run ORDER BY id DESC LIMIT ?", (limit,)
        )

    def last_successful(self, module: str, dataset: str) -> dict | None:
        return self.db.query_one(
            "SELECT * FROM collection_run WHERE module = ? AND dataset = ?"
            " AND outcome = 'success' ORDER BY id DESC LIMIT 1",
            (module, dataset),
        )


class SnapshotRepository:
    """Idempotent, period-scoped snapshot writes.

    ADR-0003: re-running a collection for a period already held replaces that
    period's rows rather than appending duplicates. This is what makes
    restatement handling safe.
    """

    def __init__(self, db: Database, table: str, period_column: str = "reporting_period") -> None:
        self.db = db
        self.table = table
        self.period_column = period_column

    def replace_period(self, period: str, rows: Iterable[dict[str, Any]],
                       columns: Sequence[str]) -> int:
        rows = list(rows)
        placeholders = ", ".join("?" for _ in columns)
        collist = ", ".join(columns)
        with self.db.write() as conn:
            conn.execute(
                f"DELETE FROM {self.table} WHERE {self.period_column} = ?", (period,)
            )
            conn.executemany(
                f"INSERT INTO {self.table} ({collist}) VALUES ({placeholders})",
                [tuple(r.get(c) for c in columns) for r in rows],
            )
        return len(rows)

    def periods(self) -> list[str]:
        return [
            r[self.period_column]
            for r in self.db.query(
                f"SELECT DISTINCT {self.period_column} FROM {self.table}"
                f" ORDER BY {self.period_column}"
            )
        ]

    def latest_period(self) -> str | None:
        row = self.db.query_one(
            f"SELECT MAX({self.period_column}) AS p FROM {self.table}"
        )
        return row["p"] if row and row["p"] else None


class JobRunRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def start(self, job_name: str, job_type: str) -> int:
        with self.db.write() as conn:
            cur = conn.execute(
                "INSERT INTO job_run (job_name, job_type, started_utc, outcome)"
                " VALUES (?, ?, ?, 'running')",
                (job_name, job_type, utcnow()),
            )
            return int(cur.lastrowid)

    def finish(self, job_id: int, outcome: str, detail: str | None = None) -> None:
        with self.db.write() as conn:
            conn.execute(
                "UPDATE job_run SET finished_utc = ?, outcome = ?, detail = ?"
                " WHERE id = ?",
                (utcnow(), outcome, (detail or "")[:2000] or None, job_id),
            )

    def is_running(self, job_name: str) -> bool:
        row = self.db.query_one(
            "SELECT COUNT(*) AS c FROM job_run WHERE job_name = ? AND outcome = 'running'",
            (job_name,),
        )
        return bool(row and row["c"])

    def recent(self, limit: int = 50) -> list[dict]:
        return self.db.query("SELECT * FROM job_run ORDER BY id DESC LIMIT ?", (limit,))
