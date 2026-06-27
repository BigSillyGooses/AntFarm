"""Idempotency: the same request_id runs its effect exactly once."""

from __future__ import annotations

import pytest
from antfarm_c13_durable import DurableExecutor
from antfarm_c13_durable.executor import KIND_DIVERGENCE, KIND_INTENT, KIND_RESULT
from antfarm_core.control import ActionRequest

pytestmark = pytest.mark.unit


def _req(request_id="r-1", action="write", **ctx):
    return ActionRequest(
        request_id=request_id,
        principal="agent-7",
        action=action,
        resource="bucket/object",
        context=ctx,
        trace_id="trace-abc",
    )


def test_same_request_id_runs_effect_once(executor):
    counter = {"n": 0}

    def effect():
        counter["n"] += 1
        return {"n": counter["n"]}

    first = executor.submit(_req(), effect)
    second = executor.submit(_req(), effect)

    assert counter["n"] == 1, "effect must run exactly once across retries"
    assert first.committed is True
    assert first.replayed is False
    assert first.result == {"n": 1}

    assert second.committed is True
    assert second.replayed is True, "second submit must be served from the journal"
    assert second.result == {"n": 1}


def test_replay_does_not_call_effect_at_all(executor):
    calls = []
    executor.submit(_req(), lambda: calls.append("a") or {"ok": True})

    # A second effect that would explode if called proves replay never invokes it.
    def boom():
        raise AssertionError("effect re-run on replay!")

    res = executor.submit(_req(), boom)
    assert res.replayed is True
    assert res.result == {"ok": True}
    assert calls == ["a"]


def test_intent_then_result_journaled_to_audit(executor, audit):
    executor.submit(_req(request_id="r-journal"), lambda: {"x": 1})
    kinds = [r.kind for r in audit.read_all()]
    assert kinds.count(KIND_INTENT) == 1
    assert kinds.count(KIND_RESULT) == 1
    # intent precedes result
    assert kinds.index(KIND_INTENT) < kinds.index(KIND_RESULT)


def test_divergent_replay_fails_closed(executor, audit):
    """Same request_id, different intent -> divergence, not a silent stale replay."""
    executor.submit(_req(request_id="r-div", action="write"), lambda: {"v": 1})
    ran = {"again": False}

    def effect2():
        ran["again"] = True
        return {"v": 2}

    res = executor.submit(_req(request_id="r-div", action="DELETE"), effect2)
    assert res.committed is False, "divergent retry must fail closed"
    assert res.error and "diverg" in res.error.lower()
    assert ran["again"] is False, "divergent retry must NOT run a new effect"
    assert any(r.kind == KIND_DIVERGENCE for r in audit.read_all())


def test_distinct_request_ids_each_run(executor):
    counter = {"n": 0}

    def effect():
        counter["n"] += 1
        return {"n": counter["n"]}

    executor.submit(_req(request_id="a"), effect)
    executor.submit(_req(request_id="b"), effect)
    assert counter["n"] == 2


def test_index_survives_executor_restart(audit, tmp_path):
    """Committed result is replayed even by a brand-new executor over the same index
    (durable journal, not in-memory dedup)."""
    index_path = str(tmp_path / "idx.sqlite")
    counter = {"n": 0}

    def effect():
        counter["n"] += 1
        return {"n": counter["n"]}

    ex1 = DurableExecutor(audit, index_path)
    ex1.submit(_req(request_id="persist"), effect)
    ex1.close()

    ex2 = DurableExecutor(audit, index_path)
    res = ex2.submit(_req(request_id="persist"), effect)
    ex2.close()

    assert counter["n"] == 1
    assert res.replayed is True
    assert res.result == {"n": 1}
