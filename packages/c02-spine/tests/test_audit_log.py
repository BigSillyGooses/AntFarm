"""Append-only / hash-chain / tamper-evidence tests for SqliteAuditLog."""

from __future__ import annotations

import json
import sqlite3

import pytest
from antfarm_c02_spine import SqliteAuditLog
from antfarm_c02_spine.audit_log import _TABLE
from antfarm_core.audit import GENESIS_HASH, AuditLog, SpanIngest


def test_implements_protocols():
    log = SqliteAuditLog(":memory:")
    assert isinstance(log, AuditLog)
    assert isinstance(log, SpanIngest)


def test_append_assigns_gapless_zero_based_seq_and_genesis_prev_hash():
    log = SqliteAuditLog(":memory:")
    r0 = log.append("event", "actor", {"i": 0})
    r1 = log.append("event", "actor", {"i": 1})
    r2 = log.append("event", "actor", {"i": 2})
    assert [r.seq for r in (r0, r1, r2)] == [0, 1, 2]
    assert r0.prev_hash == GENESIS_HASH
    assert r1.prev_hash == r0.record_hash
    assert r2.prev_hash == r1.record_hash


def test_record_hash_matches_independent_recompute():
    # The stored hash must equal AuditRecord.recompute_hash() so an external
    # verifier (antfarm_core) agrees with the producer.
    log = SqliteAuditLog(":memory:")
    log.append("span", "actor", {"gen_ai.request.model": "x", "n": 3}, trace_id="t")
    for rec in log.read_all():
        assert rec.record_hash == rec.recompute_hash()


def test_read_all_ordered_and_complete():
    log = SqliteAuditLog(":memory:")
    for i in range(5):
        log.append("event", "actor", {"i": i})
    recs = log.read_all()
    assert [r.seq for r in recs] == [0, 1, 2, 3, 4]
    assert [r.payload["i"] for r in recs] == [0, 1, 2, 3, 4]


def test_verify_chain_intact():
    log = SqliteAuditLog(":memory:")
    for i in range(10):
        log.append("event", "actor", {"i": i})
    proof = log.verify_chain()
    assert proof.intact is True
    assert proof.length == 10
    assert proof.broken_at_seq is None
    assert proof.reason is None


# ---- Safety: append-only triggers fire on raw UPDATE/DELETE -----------------


def test_raw_update_is_rejected_by_trigger():
    log = SqliteAuditLog(":memory:")
    log.append("event", "actor", {"i": 0})
    with pytest.raises(sqlite3.IntegrityError):
        # Use the same connection -> the BEFORE UPDATE trigger must abort.
        log._conn.execute(f"UPDATE {_TABLE} SET actor = 'evil' WHERE seq = 0")


def test_raw_delete_is_rejected_by_trigger():
    log = SqliteAuditLog(":memory:")
    log.append("event", "actor", {"i": 0})
    with pytest.raises(sqlite3.IntegrityError):
        log._conn.execute(f"DELETE FROM {_TABLE} WHERE seq = 0")
    # Record still present.
    assert len(log.read_all()) == 1


def test_triggers_protect_file_backed_db_from_second_connection(tmp_path):
    path = str(tmp_path / "audit.db")
    log = SqliteAuditLog(path)
    log.append("event", "actor", {"i": 0})
    log.close()
    other = sqlite3.connect(path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            other.execute(f"UPDATE {_TABLE} SET actor = 'evil' WHERE seq = 0")
        with pytest.raises(sqlite3.IntegrityError):
            other.execute(f"DELETE FROM {_TABLE} WHERE seq = 0")
    finally:
        other.close()


# ---- Safety: tamper-evidence even when triggers are dropped at rest ---------


def test_at_rest_tamper_detected_after_dropping_triggers(tmp_path):
    """Simulate a determined attacker who drops the triggers and edits a payload
    directly in the SQLite file. The hash chain must still flag the tampering."""
    path = str(tmp_path / "audit.db")
    log = SqliteAuditLog(path)
    for i in range(4):
        log.append("event", "actor", {"i": i})
    assert log.verify_chain().intact is True
    log.close()

    # Second connection: drop the append-only triggers, then mutate seq=2's payload.
    attacker = sqlite3.connect(path)
    attacker.executescript(
        f"DROP TRIGGER IF EXISTS {_TABLE}_no_update;DROP TRIGGER IF EXISTS {_TABLE}_no_delete;"
    )
    tampered_payload = json.dumps({"i": 999}, sort_keys=True, separators=(",", ":"))
    attacker.execute(f"UPDATE {_TABLE} SET payload = ? WHERE seq = 2", (tampered_payload,))
    attacker.commit()
    attacker.close()

    # Reopen via a fresh log and verify the chain reports the break.
    reopened = SqliteAuditLog(path)
    proof = reopened.verify_chain()
    assert proof.intact is False
    assert proof.reason == "hash_mismatch"
    assert proof.broken_at_seq == 2
