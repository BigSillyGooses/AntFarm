"""Crash-during-effect: an intent journaled with no result -> recover() marks or
redrives WITHOUT double-applying."""

from __future__ import annotations

import pytest
from antfarm_c13_durable import DurableExecutor
from antfarm_c13_durable.index import (
    STATUS_COMMITTED,
    STATUS_FAILED,
    IdempotencyIndex,
)
from antfarm_core.control import ActionRequest

pytestmark = pytest.mark.unit


def _req(rid="crash-1"):
    return ActionRequest(
        request_id=rid,
        principal="agent",
        action="charge",
        resource="card/123",
        context={"amount": 10},
        trace_id="t-crash",
    )


def test_dangling_intent_marked_failed_when_not_safe(audit, tmp_path):
    """Hard crash: an INTENT row exists with no result. recover() with no redrive
    marks it FAILED so a possibly half-applied effect is never re-run."""
    index_path = str(tmp_path / "crash_index.sqlite")
    ex = DurableExecutor(audit, index_path)

    # Simulate the crash window directly: journal intent + write INTENT row, then
    # "crash" before committing (no result record, status stays INTENT).
    from antfarm_c13_durable.executor import (
        KIND_INTENT,
        compute_intent_hash,
    )

    req = _req()
    ih = compute_intent_hash(req)
    audit.append(
        kind=KIND_INTENT,
        actor="c13-durable",
        payload={"request_id": req.request_id, "intent_hash": ih},
        trace_id=req.trace_id,
    )
    ex.index.put_intent(req.request_id, ih, req.trace_id)
    # <-- crash here: no result ever committed.

    # Resume.
    results = ex.recover(safe_to_redrive=False)
    ex.close()

    assert len(results) == 1
    assert results[0].request_id == req.request_id
    assert results[0].committed is False

    # The index row is now FAILED, so a subsequent submit will NOT run the effect.
    idx = IdempotencyIndex(index_path)
    entry = idx.get(req.request_id)
    idx.close()
    assert entry is not None
    assert entry.status == STATUS_FAILED


def test_failed_request_not_double_applied_on_resubmit(audit, tmp_path):
    index_path = str(tmp_path / "crash_index2.sqlite")
    ex = DurableExecutor(audit, index_path)

    from antfarm_c13_durable.executor import KIND_INTENT, compute_intent_hash

    req = _req("crash-2")
    ih = compute_intent_hash(req)
    audit.append(
        kind=KIND_INTENT,
        actor="c13-durable",
        payload={"request_id": req.request_id, "intent_hash": ih},
        trace_id=req.trace_id,
    )
    ex.index.put_intent(req.request_id, ih, req.trace_id)
    ex.recover(safe_to_redrive=False)

    ran = {"n": 0}

    def effect():
        ran["n"] += 1
        return {"applied": True}

    res = ex.submit(req, effect)
    ex.close()
    assert ran["n"] == 0, "a recovery-failed request must never run its effect"
    assert res.committed is False


def test_dangling_intent_redriven_idempotently_when_safe(audit, tmp_path):
    """When the caller asserts the effect is idempotent-safe and supplies it,
    recover() drives it EXACTLY once and flips the row to COMMITTED."""
    index_path = str(tmp_path / "crash_index3.sqlite")
    ex = DurableExecutor(audit, index_path)

    from antfarm_c13_durable.executor import KIND_INTENT, compute_intent_hash

    req = _req("crash-3")
    ih = compute_intent_hash(req)
    audit.append(
        kind=KIND_INTENT,
        actor="c13-durable",
        payload={"request_id": req.request_id, "intent_hash": ih},
        trace_id=req.trace_id,
    )
    ex.index.put_intent(req.request_id, ih, req.trace_id)

    applied = {"n": 0}

    def safe_effect():
        applied["n"] += 1
        return {"reconciled": True}

    results = ex.recover({req.request_id: safe_effect}, safe_to_redrive=True)

    assert len(results) == 1
    assert results[0].committed is True
    assert results[0].result == {"reconciled": True}
    assert applied["n"] == 1

    # And a later submit replays — does NOT re-drive.
    res = ex.submit(req, safe_effect)
    ex.close()
    assert res.replayed is True
    assert applied["n"] == 1, "redriven effect must not run again on later submit"

    idx = IdempotencyIndex(index_path)
    entry = idx.get(req.request_id)
    idx.close()
    assert entry.status == STATUS_COMMITTED


def test_no_dangling_intents_after_clean_submit(executor):
    executor.submit(_req("clean"), lambda: {"ok": True})
    assert executor.index.pending_intents() == []


def test_effect_raising_in_submit_fails_closed_no_commit(executor):
    """An effect that raises during submit must NOT commit and must leave the request
    re-resolvable (FAILED), never a half-claimed success."""
    def boom():
        raise RuntimeError("effect exploded")

    res = executor.submit(_req("boom"), boom)
    assert res.committed is False
    assert res.error and "effect exploded" in res.error
    # No dangling INTENT — it resolved to FAILED, so it won't be re-driven blindly.
    assert executor.index.pending_intents() == []
    entry = executor.index.get("boom")
    assert entry is not None and entry.status == STATUS_FAILED
