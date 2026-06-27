"""The idempotency index — a small SQLite table, in C1.3's OWN database file.

This is deliberately a *separate* store from the audit spine: the audit log is the
append-only hash-chained truth of *what was journaled*; this index is the fast
lookup of *what already committed*, keyed by ``request_id`` (the idempotency key on
``ActionRequest``). Keeping it in its own db at ``index_path`` means the executor
can answer "have I run this effect before?" with one indexed read, and the spine
stays a pure append-only chain.

Status lifecycle for one request_id:
    INTENT   — intent journaled, effect not yet known-complete (crash window)
    COMMITTED — effect ran exactly once, result record journaled
    FAILED   — recovery decided the half-applied/crashed effect must not be redriven
"""

from __future__ import annotations

import json
import sqlite3
import threading
from typing import Any

STATUS_INTENT = "INTENT"
STATUS_COMMITTED = "COMMITTED"
STATUS_FAILED = "FAILED"

_TABLE = "idempotency_index"

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {_TABLE} (
    request_id   TEXT PRIMARY KEY,
    status       TEXT NOT NULL,
    intent_hash  TEXT NOT NULL,
    result_json  TEXT,
    error        TEXT,
    trace_id     TEXT
);
"""


class IndexEntry:
    """A row of the idempotency index."""

    __slots__ = ("request_id", "status", "intent_hash", "result", "error", "trace_id")

    def __init__(
        self,
        request_id: str,
        status: str,
        intent_hash: str,
        result: dict | None,
        error: str | None,
        trace_id: str | None,
    ) -> None:
        self.request_id = request_id
        self.status = status
        self.intent_hash = intent_hash
        self.result = result
        self.error = error
        self.trace_id = trace_id

    @property
    def committed(self) -> bool:
        return self.status == STATUS_COMMITTED


class IdempotencyIndex:
    """SQLite idempotency index over its own table/db at ``index_path``."""

    def __init__(self, index_path: str) -> None:
        self.index_path = index_path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            index_path, check_same_thread=False, isolation_level=None
        )
        self._conn.execute("PRAGMA journal_mode=WAL;")
        with self._lock:
            self._conn.execute(_SCHEMA)

    def get(self, request_id: str) -> IndexEntry | None:
        with self._lock:
            cur = self._conn.execute(
                f"SELECT request_id, status, intent_hash, result_json, error, trace_id "
                f"FROM {_TABLE} WHERE request_id = ?",
                (request_id,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        return self._row(row)

    def put_intent(self, request_id: str, intent_hash: str, trace_id: str | None) -> None:
        """Record (or leave) an INTENT row. Idempotent: never downgrades a COMMITTED
        row back to INTENT — a committed result is final."""
        with self._lock:
            self._conn.execute(
                f"INSERT INTO {_TABLE} (request_id, status, intent_hash, trace_id) "
                f"VALUES (?, ?, ?, ?) "
                f"ON CONFLICT(request_id) DO NOTHING",
                (request_id, STATUS_INTENT, intent_hash, trace_id),
            )

    def mark_committed(
        self,
        request_id: str,
        intent_hash: str,
        result: dict | None,
        trace_id: str | None,
    ) -> None:
        result_json = json.dumps(result, sort_keys=True) if result is not None else None
        with self._lock:
            self._conn.execute(
                f"INSERT INTO {_TABLE} (request_id, status, intent_hash, result_json, error, trace_id) "
                f"VALUES (?, ?, ?, ?, NULL, ?) "
                f"ON CONFLICT(request_id) DO UPDATE SET "
                f"status=excluded.status, intent_hash=excluded.intent_hash, "
                f"result_json=excluded.result_json, error=NULL",
                (request_id, STATUS_COMMITTED, intent_hash, result_json, trace_id),
            )

    def mark_failed(self, request_id: str, intent_hash: str, error: str) -> None:
        with self._lock:
            self._conn.execute(
                f"INSERT INTO {_TABLE} (request_id, status, intent_hash, error) "
                f"VALUES (?, ?, ?, ?) "
                f"ON CONFLICT(request_id) DO UPDATE SET status=excluded.status, error=excluded.error",
                (request_id, STATUS_FAILED, intent_hash, error),
            )

    def pending_intents(self) -> list[IndexEntry]:
        """All rows still in INTENT status (journaled but never committed/failed)."""
        with self._lock:
            cur = self._conn.execute(
                f"SELECT request_id, status, intent_hash, result_json, error, trace_id "
                f"FROM {_TABLE} WHERE status = ?",
                (STATUS_INTENT,),
            )
            rows = cur.fetchall()
        return [self._row(r) for r in rows]

    @staticmethod
    def _row(row: tuple[Any, ...]) -> IndexEntry:
        request_id, status, intent_hash, result_json, error, trace_id = row
        return IndexEntry(
            request_id=request_id,
            status=status,
            intent_hash=intent_hash,
            result=json.loads(result_json) if result_json is not None else None,
            error=error,
            trace_id=trace_id,
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> IdempotencyIndex:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
