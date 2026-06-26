"""Ledger capture: token/cost/latency populated in the returned ScoredRun.ledger."""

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


def test_ledger_aggregates_sut_reported_usage():
    """SUT self-reports 13 in / 5 out tokens and $0.002 per call over 5 samples."""
    sut = StubSut(
        dict(GSM8K_FIXTURE_ANSWERS),
        sut_id="stub-ledger",
        input_tokens=13,
        output_tokens=5,
        cost_usd=0.002,
    )
    sr = Harness().run_suite(sut, _fixture_taskset(), Budget(k=1, max_wall_clock_s=60))

    ledger = sr.ledger
    assert ledger.input_tokens == 13 * 5
    assert ledger.output_tokens == 5 * 5
    assert ledger.total_tokens == (13 + 5) * 5
    assert ledger.cost_usd == pytest.approx(0.002 * 5)
    assert ledger.model_calls == 5
    assert ledger.iterations == 1
    # Wall clock and per-sample latencies are populated.
    assert ledger.wall_clock_s > 0.0
    assert len(ledger.sample_latencies_s) == 5
    assert ledger.latency_p50_s is not None
    assert ledger.latency_p95_s is not None


def test_ledger_scales_with_epochs():
    sut = StubSut(
        dict(GSM8K_FIXTURE_ANSWERS),
        sut_id="stub-ledger-k2",
        input_tokens=10,
        output_tokens=10,
        cost_usd=0.001,
    )
    sr = Harness().run_suite(sut, _fixture_taskset(), Budget(k=2, max_wall_clock_s=60))
    # 5 samples * 2 epochs = 10 calls.
    assert sr.ledger.model_calls == 10
    assert sr.ledger.input_tokens == 10 * 10
    assert sr.ledger.cost_usd == pytest.approx(0.001 * 10)
    assert len(sr.ledger.sample_latencies_s) == 10


def test_cost_per_success_uses_ledger():
    sut = StubSut(
        dict(GSM8K_FIXTURE_ANSWERS),
        sut_id="stub-cps",
        input_tokens=1,
        output_tokens=1,
        cost_usd=0.01,
    )
    sr = Harness().run_suite(sut, _fixture_taskset(), Budget(k=1, max_wall_clock_s=60))
    # All 5 pass; total cost 5*0.01 = 0.05; cost per success = 0.05/5 = 0.01.
    assert sr.cost_per_success() == pytest.approx(0.01)
