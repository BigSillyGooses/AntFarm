"""C0-core: the hash-chaining scheme — intact, byte-flip, deletion, reorder, splice.

The verifier is the contract C0.2 must satisfy; testing it on hand-built chains
pins the scheme so producer and auditor agree.
"""

from antfarm_core.audit import (
    GENESIS_HASH,
    AuditRecord,
    compute_record_hash,
    verify_records,
)


def _chain(payloads: list[dict]) -> list[AuditRecord]:
    recs: list[AuditRecord] = []
    prev = GENESIS_HASH
    for i, payload in enumerate(payloads):
        core = {
            "seq": i,
            "timestamp": f"t{i}",
            "kind": "event",
            "actor": "test",
            "trace_id": None,
            "payload": payload,
        }
        h = compute_record_hash(prev, core)
        recs.append(
            AuditRecord(
                seq=i,
                timestamp=f"t{i}",
                kind="event",
                actor="test",
                trace_id=None,
                payload=payload,
                prev_hash=prev,
                record_hash=h,
            )
        )
        prev = h
    return recs


def test_intact_chain_verifies():
    recs = _chain([{"x": 1}, {"y": 2}, {"z": 3}])
    proof = verify_records(recs)
    assert proof.intact is True
    assert proof.length == 3
    assert proof.broken_at_seq is None
    assert proof.head_hash == recs[-1].record_hash


def test_empty_chain_is_intact():
    proof = verify_records([])
    assert proof.intact is True
    assert proof.head_hash == GENESIS_HASH


def test_byte_flip_detected():
    recs = _chain([{"x": 1}, {"y": 2}])
    recs[1].payload = {"y": 999}  # mutate content, do NOT recompute hash
    proof = verify_records(recs)
    assert proof.intact is False
    assert proof.reason == "hash_mismatch"
    assert proof.broken_at_seq == 1


def test_deletion_detected_as_seq_gap():
    recs = _chain([{"x": 1}, {"y": 2}, {"z": 3}])
    del recs[1]  # seqs become 0, 2
    proof = verify_records(recs)
    assert proof.intact is False
    assert proof.reason == "seq_gap"
    assert proof.broken_at_seq == 2


def test_reorder_detected():
    recs = _chain([{"x": 1}, {"y": 2}, {"z": 3}])
    recs[1], recs[2] = recs[2], recs[1]  # seqs 0, 2, 1
    proof = verify_records(recs)
    assert proof.intact is False


def test_splice_detected_as_prev_hash_mismatch():
    # A record whose own hash is internally consistent but whose prev_hash does
    # not chain to the real predecessor (a forged splice).
    recs = _chain([{"x": 1}, {"y": 2}, {"z": 3}])
    forged_prev = "f" * 64
    core = recs[1].hashed_core()
    recs[1].prev_hash = forged_prev
    recs[1].record_hash = compute_record_hash(forged_prev, core)
    proof = verify_records(recs)
    assert proof.intact is False
    assert proof.reason == "prev_hash_mismatch"
    assert proof.broken_at_seq == 1
