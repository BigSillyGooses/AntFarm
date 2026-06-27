"""SQLite-backed append-only, hash-chained audit log (C0.2 spine).

A single append-only table holds the hash chain defined by ``antfarm_core.audit``.
Defence-in-depth: BEFORE UPDATE / BEFORE DELETE triggers RAISE(ABORT, ...) so that
under normal operation the table cannot be mutated in place even by a direct SQL
connection — the only legal mutation is ``INSERT`` via :meth:`SqliteAuditLog.append`.
A privileged attacker who drops the triggers and edits a row at rest is still
*detected* by the hash chain via :meth:`verify_chain` (byte-flip → ``hash_mismatch``,
deletion within the sequence → ``seq_gap``, reorder/splice → ``prev_hash_mismatch``).

Known limitation (by design at Phase 0): the chain links each record only to its
predecessor, so it detects edits, reorders, and gap-creating deletions *within the
retained sequence*, but it cannot by itself detect **truncation of the most recent
tail** — an attacker who drops the triggers, deletes a contiguous run of the newest
records, and resumes appending produces a chain that re-verifies cleanly from
genesis. Detecting tail truncation requires anchoring the head hash *and* length in
an external append-only store (a control-plane concern addressed in Phase 1); this
spine deliberately does not over-claim that guarantee.

Implements both the ``AuditLog`` and ``SpanIngest`` protocols from
``antfarm_core.audit``.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone

from antfarm_core.audit import (
    GENESIS_HASH,
    AuditRecord,
    IntegrityProof,
    canonical_json,
    compute_record_hash,
    verify_records,
)

from .privacy import PrivacyPolicy

_TABLE = "audit_records"

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {_TABLE} (
    seq        INTEGER PRIMARY KEY,
    timestamp  TEXT NOT NULL,
    kind       TEXT NOT NULL,
    actor      TEXT NOT NULL,
    trace_id   TEXT,
    payload    TEXT NOT NULL,
    prev_hash  TEXT NOT NULL,
    record_hash TEXT NOT NULL
);
"""

# Append-only enforcement at the storage layer. These fire for ANY connection to
# the database file, including a hostile one, making in-place edits/deletes abort.
_TRIGGER_NO_UPDATE = f"""
CREATE TRIGGER IF NOT EXISTS {_TABLE}_no_update
BEFORE UPDATE ON {_TABLE}
BEGIN
    SELECT RAISE(ABORT, 'audit_records is append-only: UPDATE forbidden');
END;
"""

_TRIGGER_NO_DELETE = f"""
CREATE TRIGGER IF NOT EXISTS {_TABLE}_no_delete
BEFORE DELETE ON {_TABLE}
BEGIN
    SELECT RAISE(ABORT, 'audit_records is append-only: DELETE forbidden');
END;
"""


class SpanValidationError(ValueError):
    """Raised when an ingested span is malformed (fail-closed, never silently dropped)."""


class SqliteAuditLog:
    """Append-only hash-chained audit log over a single SQLite table.

    Path may be ``":memory:"`` or a filesystem path. Thread-safe appends via an
    internal lock; one connection per instance (``check_same_thread=False``).
    """

    def __init__(
        self,
        path: str = ":memory:",
        *,
        privacy: PrivacyPolicy | None = None,
        actor: str = "c02-spine",
    ):
        self.path = path
        self.actor = actor
        self.privacy = privacy or PrivacyPolicy()
        self._lock = threading.RLock()
        # isolation_level=None -> autocommit; we manage atomicity per-append.
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute(_SCHEMA)
            self._conn.execute(_TRIGGER_NO_UPDATE)
            self._conn.execute(_TRIGGER_NO_DELETE)

    # ---- AuditLog protocol ------------------------------------------------

    def append(
        self, kind: str, actor: str, payload: dict, trace_id: str | None = None
    ) -> AuditRecord:
        """Append a record, computing seq/prev_hash/record_hash under lock.

        ``seq`` is the next gapless 0-based int; ``prev_hash`` is the previous
        ``record_hash`` (or GENESIS_HASH for seq 0). The hash is computed over the
        exact ``AuditRecord.hashed_core()`` shape so an external verifier agrees.
        """
        with self._lock:
            cur = self._conn.execute(
                f"SELECT seq, record_hash FROM {_TABLE} ORDER BY seq DESC LIMIT 1"
            )
            row = cur.fetchone()
            if row is None:
                seq = 0
                prev_hash = GENESIS_HASH
            else:
                seq = int(row[0]) + 1
                prev_hash = row[1]

            timestamp = datetime.now(timezone.utc).isoformat()
            # Canonicalize payload for storage so what we hash == what we read back.
            # Use the SINGLE source of truth (antfarm_core.canonical_json) rather than a
            # hand-rolled json.dumps: the latter omitted default=str (so a datetime/Decimal
            # payload crashed append() even though the hashing path tolerates it) and
            # ensure_ascii=False (so the stored TEXT bytes diverged from the canonical bytes
            # the hash is taken over for non-ASCII payloads).
            stored_payload_json = canonical_json(payload).decode("utf-8")
            # Round-trip to the exact dict the hash will be (and read_all will be)
            # computed over, so producer and verifier see identical bytes.
            payload_for_hash = json.loads(stored_payload_json)

            hashed_core = {
                "seq": seq,
                "timestamp": timestamp,
                "kind": kind,
                "actor": actor,
                "trace_id": trace_id,
                "payload": payload_for_hash,
            }
            record_hash = compute_record_hash(prev_hash, hashed_core)

            self._conn.execute(
                f"INSERT INTO {_TABLE} (seq, timestamp, kind, actor, trace_id, payload, prev_hash, record_hash) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    seq,
                    timestamp,
                    kind,
                    actor,
                    trace_id,
                    stored_payload_json,
                    prev_hash,
                    record_hash,
                ),
            )
            return AuditRecord(
                seq=seq,
                timestamp=timestamp,
                kind=kind,
                actor=actor,
                trace_id=trace_id,
                payload=payload_for_hash,
                prev_hash=prev_hash,
                record_hash=record_hash,
            )

    def read_all(self) -> list[AuditRecord]:
        """Return all records ordered by seq ascending."""
        with self._lock:
            cur = self._conn.execute(
                f"SELECT seq, timestamp, kind, actor, trace_id, payload, prev_hash, record_hash "
                f"FROM {_TABLE} ORDER BY seq ASC"
            )
            rows = cur.fetchall()
        return [self._row_to_record(r) for r in rows]

    def by_trace(self, trace_id: str) -> list[AuditRecord]:
        """Return records for one trace_id, ordered by seq ascending."""
        with self._lock:
            cur = self._conn.execute(
                f"SELECT seq, timestamp, kind, actor, trace_id, payload, prev_hash, record_hash "
                f"FROM {_TABLE} WHERE trace_id = ? ORDER BY seq ASC",
                (trace_id,),
            )
            rows = cur.fetchall()
        return [self._row_to_record(r) for r in rows]

    def verify_chain(self) -> IntegrityProof:
        """Verify the full chain with the shared ``antfarm_core`` verifier."""
        return verify_records(self.read_all())

    # ---- SpanIngest protocol ---------------------------------------------

    def ingest_span(self, span: dict, trace_id: str | None = None) -> AuditRecord:
        """Validate, privacy-filter, and append a GenAI span as a kind="span" record.

        Fail-closed: a malformed span (not a dict, or carrying no recognizable
        GenAI signal) raises :class:`SpanValidationError` rather than being stored
        as if valid or silently dropped.
        """
        validated = self._validate_span(span)
        filtered = self.privacy.redact(validated)
        return self.append(kind="span", actor=self.actor, payload=filtered, trace_id=trace_id)

    @staticmethod
    def _validate_span(span: dict) -> dict:
        if not isinstance(span, dict):
            raise SpanValidationError(f"span must be a dict, got {type(span).__name__}")
        if not span:
            raise SpanValidationError("span is empty")
        # A valid GenAI span must carry at least one gen_ai.* attribute. This is
        # the schema floor: spans with no GenAI signal are rejected rather than
        # quietly recorded, so a wrong-schema producer is caught at the boundary.
        if not any(isinstance(k, str) and k.startswith("gen_ai.") for k in span):
            raise SpanValidationError(
                "span carries no gen_ai.* attribute; refusing to ingest (wrong schema)"
            )
        return span

    # ---- helpers ----------------------------------------------------------

    @staticmethod
    def _row_to_record(row: tuple) -> AuditRecord:
        seq, timestamp, kind, actor, trace_id, payload_json, prev_hash, record_hash = row
        return AuditRecord(
            seq=seq,
            timestamp=timestamp,
            kind=kind,
            actor=actor,
            trace_id=trace_id,
            payload=json.loads(payload_json),
            prev_hash=prev_hash,
            record_hash=record_hash,
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> SqliteAuditLog:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
