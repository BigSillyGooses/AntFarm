"""External anchor: catches at-rest tail-truncation that the spine's own chain
cannot. This is the adversarial test — it exercises the REAL failure (a privileged
SQL connection drops the append-only triggers and DELETEs the newest rows), and
proves the live chain STILL self-verifies, so only the external anchor catches it."""

from __future__ import annotations

import sqlite3

import pytest
from antfarm_c02_spine import SqliteAuditLog
from antfarm_c13_durable import (
    AnchorStore,
    DurableExecutor,
    verify_against_anchor,
)
from antfarm_core.control import ActionRequest

pytestmark = pytest.mark.unit


def _req(rid):
    return ActionRequest(
        request_id=rid,
        principal="agent",
        action="step",
        resource=f"r/{rid}",
        context={},
        trace_id="anchor-trace",
    )


def _privileged_tail_truncate(db_path: str, n_newest: int) -> None:
    """The adversary: a privileged direct connection drops the spine's append-only
    triggers and DELETEs the n newest rows at rest, then resumes."""
    conn = sqlite3.connect(db_path, isolation_level=None)
    try:
        conn.execute("DROP TRIGGER IF EXISTS audit_records_no_update")
        conn.execute("DROP TRIGGER IF EXISTS audit_records_no_delete")
        conn.execute(
            "DELETE FROM audit_records WHERE seq IN "
            "(SELECT seq FROM audit_records ORDER BY seq DESC LIMIT ?)",
            (n_newest,),
        )
    finally:
        conn.close()


def test_anchor_detects_tail_truncation(tmp_path):
    db_path = str(tmp_path / "audit.sqlite")
    anchor = AnchorStore(str(tmp_path / "anchor.log"))

    log = SqliteAuditLog(db_path)
    ex = DurableExecutor(log, str(tmp_path / "index.sqlite"))

    # Build a real chain via durable submits (intent+result records each).
    for i in range(5):
        ex.submit(_req(f"s{i}"), lambda i=i: {"i": i})

    # Anchor the chain's (length, head) into the EXTERNAL append-only file.
    before = log.verify_chain()
    assert before.intact
    anchor.write(before.length, before.head_hash)
    anchored_length = before.length

    ex.close()
    log.close()

    # --- adversary truncates the newest records at rest ---
    _privileged_tail_truncate(db_path, n_newest=4)

    # Reopen and observe: the SPINE'S OWN chain still verifies cleanly (this is the
    # documented C0.2 gap — truncation from the tail leaves a genesis-valid chain).
    log2 = SqliteAuditLog(db_path)
    self_proof = log2.verify_chain()
    assert self_proof.intact is True, (
        "the live chain alone must STILL verify after tail-truncation — that is "
        "exactly why the external anchor is needed"
    )
    assert self_proof.length < anchored_length

    # The EXTERNAL anchor is what catches it.
    verdict = verify_against_anchor(log2, anchor)
    log2.close()

    assert verdict.intact is False
    assert verdict.reason == "tail_truncated"
    assert verdict.live_length < verdict.anchored_length


def test_anchor_passes_when_chain_only_grows(tmp_path):
    db_path = str(tmp_path / "audit.sqlite")
    anchor = AnchorStore(str(tmp_path / "anchor.log"))
    log = SqliteAuditLog(db_path)
    ex = DurableExecutor(log, str(tmp_path / "index.sqlite"))

    for i in range(3):
        ex.submit(_req(f"g{i}"), lambda i=i: {"i": i})
    proof = log.verify_chain()
    anchor.write(proof.length, proof.head_hash)

    # Append more legitimately — chain grows; anchored head still present at its seq.
    for i in range(3, 6):
        ex.submit(_req(f"g{i}"), lambda i=i: {"i": i})

    verdict = verify_against_anchor(log, anchor)
    ex.close()
    log.close()
    assert verdict.intact is True
    assert verdict.live_length >= verdict.anchored_length


def test_anchor_detects_head_rewrite(tmp_path):
    """Adversary deletes newest rows then re-appends DIFFERENT records to restore the
    length — chain re-verifies, but the record at the anchored head seq no longer
    matches the anchored head hash."""
    db_path = str(tmp_path / "audit.sqlite")
    anchor = AnchorStore(str(tmp_path / "anchor.log"))
    log = SqliteAuditLog(db_path)
    ex = DurableExecutor(log, str(tmp_path / "index.sqlite"))

    for i in range(4):
        ex.submit(_req(f"h{i}"), lambda i=i: {"i": i})
    proof = log.verify_chain()
    anchor.write(proof.length, proof.head_hash)
    anchored_length = proof.length
    ex.close()
    log.close()

    # Truncate the last 2, then re-append 2 different records via the legit appender
    # (so the chain links cleanly from the new tail).
    _privileged_tail_truncate(db_path, n_newest=2)
    log2 = SqliteAuditLog(db_path)
    log2.append(kind="forged", actor="adversary", payload={"x": 1})
    log2.append(kind="forged", actor="adversary", payload={"x": 2})

    assert log2.verify_chain().intact is True
    assert log2.verify_chain().length == anchored_length

    verdict = verify_against_anchor(log2, anchor)
    log2.close()
    assert verdict.intact is False
    assert verdict.reason == "head_mismatch"


def test_no_anchor_makes_no_claim(tmp_path):
    db_path = str(tmp_path / "audit.sqlite")
    anchor = AnchorStore(str(tmp_path / "anchor.log"))
    log = SqliteAuditLog(db_path)
    log.append(kind="x", actor="a", payload={})
    verdict = verify_against_anchor(log, anchor)
    log.close()
    assert verdict.intact is True
    assert verdict.reason == "no_anchor"
