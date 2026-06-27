"""Deterministic replay: kill-and-resume a multi-step workflow; committed steps are
reproduced from the journal and never re-executed."""

from __future__ import annotations

import pytest
from antfarm_c13_durable import DurableExecutor
from antfarm_core.control import ActionRequest

pytestmark = pytest.mark.unit


def _req(step_id):
    return ActionRequest(
        request_id=f"wf-1:{step_id}",
        principal="agent",
        action="step",
        resource=f"step/{step_id}",
        context={"step": step_id},
        trace_id="wf-1",
    )


def test_kill_and_resume_reproduces_committed_steps(audit, tmp_path):
    index_path = str(tmp_path / "wf_index.sqlite")
    side_effects: list[int] = []

    def make_effect(step_id):
        def effect():
            side_effects.append(step_id)
            return {"step": step_id, "out": step_id * 10}
        return effect

    # --- first run: commit steps 0,1,2 then "crash" (drop executor) ---
    ex1 = DurableExecutor(audit, index_path)
    committed_results = {}
    for step in range(3):
        r = ex1.submit(_req(step), make_effect(step))
        committed_results[step] = r.result
        assert r.committed and not r.replayed
    ex1.close()
    assert side_effects == [0, 1, 2]

    # --- resume: a fresh executor over the SAME index replays steps 0,1,2 and only
    # newly executes steps 3,4 ---
    ex2 = DurableExecutor(audit, index_path)
    for step in range(5):
        r = ex2.submit(_req(step), make_effect(step))
        if step < 3:
            assert r.replayed is True, f"step {step} must replay, not re-execute"
            assert r.result == committed_results[step]
        else:
            assert r.replayed is False
            assert r.committed is True
    ex2.close()

    # Steps 0,1,2 side effects happened EXACTLY once total; 3,4 once each.
    assert side_effects == [0, 1, 2, 3, 4]


def test_replay_results_are_deterministic_across_many_resumes(audit, tmp_path):
    index_path = str(tmp_path / "det_index.sqlite")
    runs = {"count": 0}

    def effect():
        runs["count"] += 1
        return {"nondeterministic_marker": runs["count"]}

    ex = DurableExecutor(audit, index_path)
    first = ex.submit(_req("d"), effect)
    ex.close()

    seen = []
    for _ in range(4):
        ex_n = DurableExecutor(audit, index_path)
        r = ex_n.submit(_req("d"), effect)
        ex_n.close()
        seen.append(r.result)

    # Despite the effect being nondeterministic, every replay returns the FIRST
    # committed result, and the effect body ran only once.
    assert runs["count"] == 1
    assert all(s == first.result for s in seen)
