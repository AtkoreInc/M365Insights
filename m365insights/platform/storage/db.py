"""Database access and migration runner.

ADR-0005: modules never open a connection directly and never write raw SQL.
All access goes through this layer and the repositories built on it, which is
what keeps the Phase 2 migration to Azure SQL a platform-level change.
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

_MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"

# ADR-0005 Phase 1 accepts a single writer. This lock enforces it in-process;
# the scheduler's overlap prevention enforces it across jobs.
_write_lock = threading.Lock()


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with _write_lock:
            conn = self.connect()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict]:
        with self.read() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def migrate(self) -> list[str]:
        """Apply pending migrations in order. Idempotent."""
        applied: list[str] = []
        with self.write() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migration ("
                " version VARCHAR(64) PRIMARY KEY,"
                " applied_utc VARCHAR(32) NOT NULL)"
            )
            done = {r["version"] for r in conn.execute("SELECT version FROM schema_migration")}
            for script in sorted(_MIGRATIONS_DIR.glob("*.sql")):
                if script.stem in done:
                    continue
                conn.executescript(script.read_text())
                conn.execute(
                    "INSERT INTO schema_migration (version, applied_utc)"
                    " VALUES (?, datetime('now'))",
                    (script.stem,),
                )
                applied.append(script.stem)
        return applied
