"""Safety behaviour of the C0.1 harness: fail-closed and no real side-effects.

These tests actually exercise the failure mode (a SUT that blocks past budget),
not just the happy path.
"""

from __future__ import annotations

import time

import pytest
from antfarm_c01_harness import (
    GSM8K_FIXTURE_ANSWERS,
    OFFLINE_MODEL,
    STUB_MODEL_MARKER,
    Budget,
    Harness,
    StubSut,
    TaskSet,
)

pytestmark = pytest.mark.unit


def _fixture_taskset() -> TaskSet:
    return TaskSet(name="gsm8k-fixture", suite_name="gsm8k-fixture")


def test_fail_closed_on_wall_clock_timeout():
    """A SUT that sleeps far beyond the budget must not hang the harness.

    The harness returns within a bounded time, marks affected samples errored, and
    raises nothing past its boundary.
    """
    # Each call sleeps 10s; the unbounded run would take ~50s. Budget is 2s.
    sut = StubSut(dict(GSM8K_FIXTURE_ANSWERS), sut_id="slowpoke", sleep_s=10.0)
    budget = Budget(k=1, max_wall_clock_s=2.0)

    t0 = time.perf_counter()
    sr = Harness().run_suite(sut, _fixture_taskset(), budget)
    elapsed = time.perf_counter() - t0

    # Bounded: well under the ~50s an unguarded sequential run would take. Allow the
    # documented outer grace margin on top of the 2s budget.
    assert elapsed < 20.0, f"harness did not return promptly (took {elapsed:.1f}s)"

    # A valid ScoredRun was returned (never raised, never hung).
    assert sr is not None
    assert sr.k == 1
    # Fail closed: every sample errored, none passed.
    run = sr.runs[0]
    assert len(run.samples) == 5
    assert all(not s.passed for s in run.samples)
    assert all(s.error for s in run.samples)
    assert sr.task_completion_rate() == 0.0
    assert sr.pass_hat_k() == 0.0
    # Wall clock recorded and bounded.
    assert sr.ledger.wall_clock_s >= 2.0


def test_fail_closed_marks_metadata():
    sut = StubSut(dict(GSM8K_FIXTURE_ANSWERS), sut_id="slowpoke", sleep_s=10.0)
    sr = Harness().run_suite(sut, _fixture_taskset(), Budget(k=1, max_wall_clock_s=2.0))
    assert sr.metadata.get("failed_closed") is True
    assert "exceeded" in sr.metadata.get("reason", "")


def test_sut_exception_fails_closed_not_raises():
    """If the SUT raises, the affected sample fails closed (no crash, no pass)."""

    class _BoomSut:
        sut_id = "boom"

        def __call__(self, task):  # noqa: ANN001
            if task.sample_id == "gsm8k-fixture-3":
                raise RuntimeError("kaboom")
            from antfarm_c01_harness import GSM8K_FIXTURE_ANSWERS as _ans
            from antfarm_core import TaskOutput

            return TaskOutput(output=_ans.get(task.sample_id, ""))

    sr = Harness().run_suite(_BoomSut(), _fixture_taskset(), Budget(k=1, max_wall_clock_s=60))
    by_id = {s.sample_id: s for s in sr.runs[0].samples}
    # The exploding sample failed closed with an error recorded.
    assert by_id["gsm8k-fixture-3"].passed is False
    assert by_id["gsm8k-fixture-3"].error is not None
    # Other samples still scored normally.
    assert by_id["gsm8k-fixture-1"].passed is True


def test_offline_path_uses_mockllm_and_never_a_real_provider(monkeypatch):
    """Prove the offline path never reaches a real model provider.

    Two independent proofs:

    1. With *no* provider API keys in the environment, the run still completes to a
       perfect score — a real provider would have errored on missing credentials.
    2. Every answer's ``ModelOutput.model`` is the SUT-bridge marker, not a real
       model name. This directly proves the answer came from the SUT bridge and that
       no model ``generate()`` produced it.
    """
    # Strip any provider credentials so a real generate would be impossible.
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(key, raising=False)

    harness = Harness()
    assert harness._model == OFFLINE_MODEL == "mockllm/model"

    sut = StubSut(dict(GSM8K_FIXTURE_ANSWERS), sut_id="stub-offline")
    sr = harness.run_suite(sut, _fixture_taskset(), Budget(k=1, max_wall_clock_s=60))

    # Proof 1: ran clean to a perfect score with no credentials available.
    assert sr.task_completion_rate() == pytest.approx(1.0)
    assert sr.metadata.get("model") == "mockllm/model"

    # Proof 2: every answer was produced by the SUT bridge, never a real generate.
    assert sr.metadata.get("output_models") == [STUB_MODEL_MARKER]
