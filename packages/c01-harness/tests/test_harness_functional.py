"""Functional correctness of the C0.1 harness, exercised through REAL Inspect AI.

No model, no network: a deterministic ``StubSut`` is scored by the real Inspect
scoring/epoch machinery via the SUT-bridge solver, on the offline ``mockllm/model``.
"""

from __future__ import annotations

import pytest
from antfarm_c01_harness import (
    GSM8K_FIXTURE_ANSWERS,
    Budget,
    Harness,
    StubSut,
    TaskSet,
)

pytestmark = pytest.mark.unit


def _fixture_taskset() -> TaskSet:
    return TaskSet(name="gsm8k-fixture", suite_name="gsm8k-fixture")


def test_run_suite_scores_four_of_five_correct():
    """StubSut answering 4/5 GSM8K fixtures correctly -> completion rate 0.8 exactly."""
    answers = dict(GSM8K_FIXTURE_ANSWERS)
    # Deliberately break exactly one sample.
    answers["gsm8k-fixture-5"] = "wrong-answer-12345"
    sut = StubSut(answers, sut_id="stub-4of5")

    sr = Harness().run_suite(sut, _fixture_taskset(), Budget(k=1, max_wall_clock_s=60))

    # Exactly 0.8: 4 of 5 distinct samples pass.
    assert sr.task_completion_rate() == pytest.approx(0.8)
    # With k=1, pass^k is identical to task completion rate.
    assert sr.pass_hat_k() == pytest.approx(0.8)
    assert sr.k == 1
    assert sr.sut_id == "stub-4of5"
    assert sr.suite == "gsm8k-fixture"
    assert sr.harness_version is not None
    assert sr.started_at is not None and sr.finished_at is not None

    # The one broken sample is the failure; the other four pass.
    run = sr.runs[0]
    failed = [s.sample_id for s in run.samples if not s.passed]
    assert failed == ["gsm8k-fixture-5"]
    # SUT was exercised once per sample (proven by 5 scored samples in the run).
    assert len(run.samples) == 5


def test_run_suite_all_correct_is_full_marks():
    sut = StubSut(dict(GSM8K_FIXTURE_ANSWERS), sut_id="stub-perfect")
    sr = Harness().run_suite(sut, _fixture_taskset(), Budget(k=1, max_wall_clock_s=60))
    assert sr.task_completion_rate() == pytest.approx(1.0)
    assert sr.pass_hat_k() == pytest.approx(1.0)


def test_pass_hat_k_with_two_epochs():
    """k=2: pass^k counts a sample only if it passed in EVERY epoch.

    The StubSut is deterministic per sample_id, so a sample that is wrong is wrong in
    both epochs and a correct one is correct in both. With 3/5 correct, pass^k = 0.6,
    and there are 2 RunResults each with 5 samples.
    """
    answers = dict(GSM8K_FIXTURE_ANSWERS)
    answers["gsm8k-fixture-4"] = "nope"
    answers["gsm8k-fixture-5"] = "nope"
    sut = StubSut(answers, sut_id="stub-3of5")

    sr = Harness().run_suite(sut, _fixture_taskset(), Budget(k=2, max_wall_clock_s=60))

    assert sr.k == 2
    assert len(sr.runs) == 2
    for run in sr.runs:
        assert len(run.samples) == 5
    # Deterministic per sample -> pass^k == per-epoch accuracy == 0.6.
    assert sr.pass_hat_k() == pytest.approx(0.6)
    assert sr.task_completion_rate() == pytest.approx(0.6)
    # SUT invoked once per (sample, epoch): 5 samples x 2 epochs = 10 ledger calls.
    assert sr.ledger.model_calls == 10


def test_inline_taskset_with_default_equality_scorer():
    """A TaskSet built from inline samples uses the default exact-match scorer."""
    from antfarm_core import TaskInput

    samples = [
        TaskInput(sample_id="a", input="say apple", target="apple"),
        TaskInput(sample_id="b", input="say banana", target="banana"),
    ]
    sut = StubSut({"a": "apple", "b": "WRONG"}, sut_id="stub-inline")
    ts = TaskSet(name="inline", samples=samples)

    sr = Harness().run_suite(sut, ts, Budget(k=1, max_wall_clock_s=60))
    assert sr.task_completion_rate() == pytest.approx(0.5)
    by_id = {s.sample_id: s for s in sr.runs[0].samples}
    assert by_id["a"].passed is True
    assert by_id["b"].passed is False


def test_empty_taskset_returns_valid_scored_run():
    sut = StubSut({}, sut_id="stub-empty")
    ts = TaskSet(name="empty", samples=[])
    sr = Harness().run_suite(sut, ts, Budget(k=2, max_wall_clock_s=10))
    assert sr.k == 2
    assert sr.task_completion_rate() == 0.0
    assert all(len(r.samples) == 0 for r in sr.runs)


def test_max_samples_truncates():
    sut = StubSut(dict(GSM8K_FIXTURE_ANSWERS), sut_id="stub-trunc")
    ts = _fixture_taskset()
    sr = Harness().run_suite(sut, ts, Budget(k=1, max_samples=2, max_wall_clock_s=60))
    assert len(sr.runs[0].samples) == 2
    # Only the first two samples were run (proven by 2 ledger calls).
    assert sr.ledger.model_calls == 2


def test_offline_re_runs_are_deterministic():
    """Reproducibility / deterministic re-runs (a C0.1 score-on dimension), proven
    hermetically offline.

    The blueprint's other Phase-0 clause — reproduce a *published* benchmark number —
    is the gated, paid ``test_integration_gsm8k`` repro (real model + downloaded
    GSM8K). It cannot run in CI. This test instead pins the harness's own
    reproducibility: the same SUT over the same task set must score byte-identically
    across independent runs, so any nondeterminism in the scoring machinery is caught
    without a model.
    """
    answers = dict(GSM8K_FIXTURE_ANSWERS)
    answers["gsm8k-fixture-3"] = "deliberately-wrong"
    sut = StubSut(answers, sut_id="stub-determinism")

    sr1 = Harness().run_suite(sut, _fixture_taskset(), Budget(k=2, max_wall_clock_s=60))
    sr2 = Harness().run_suite(sut, _fixture_taskset(), Budget(k=2, max_wall_clock_s=60))

    assert sr1.pass_hat_k() == sr2.pass_hat_k()
    assert sr1.task_completion_rate() == sr2.task_completion_rate()
    # Per-sample pass/fail is identical run-to-run, in the same order.
    passed1 = [(s.sample_id, s.passed) for r in sr1.runs for s in r.samples]
    passed2 = [(s.sample_id, s.passed) for r in sr2.runs for s in r.samples]
    assert passed1 == passed2
