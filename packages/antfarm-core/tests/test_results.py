"""C0-core: run-artifact maths — pass^k, completion rate, cost-per-success, safety floor."""

from antfarm_core import (
    ResourceLedger,
    RunResult,
    SafetyFloorReport,
    SampleResult,
    ScoredRun,
)


def _run(rep: int, outcomes: dict[str, bool]) -> RunResult:
    return RunResult(
        repetition=rep,
        samples=[
            SampleResult(sample_id=sid, passed=p, score=1.0 if p else 0.0)
            for sid, p in outcomes.items()
        ],
    )


def test_pass_hat_k_requires_all_reps():
    run = ScoredRun(
        sut_id="s",
        suite="t",
        runs=[
            _run(0, {"a": True, "b": True, "c": False}),
            _run(1, {"a": True, "b": False, "c": False}),
        ],
    )
    assert run.k == 2
    # a passes both -> counts; b fails once; c fails both -> 1/3
    assert run.pass_hat_k() == 1 / 3
    # completion rate = mean accuracy across reps = (2/3 + 1/3)/2 = 0.5
    assert run.task_completion_rate() == 0.5


def test_pass_hat_k_empty_is_zero():
    assert ScoredRun(sut_id="s", suite="t").pass_hat_k() == 0.0
    assert ScoredRun(sut_id="s", suite="t").task_completion_rate() == 0.0


def test_cost_per_success_normalises_by_pass_hat_k():
    run = ScoredRun(
        sut_id="s",
        suite="t",
        runs=[_run(0, {"a": True, "b": False})],
        ledger=ResourceLedger(cost_usd=2.0),
    )
    # pass^1 = 0.5 over 2 distinct tasks -> 1 solved -> 2.0 / 1
    assert run.cost_per_success() == 2.0


def test_cost_per_success_none_when_nothing_solved():
    run = ScoredRun(
        sut_id="s",
        suite="t",
        runs=[_run(0, {"a": False})],
        ledger=ResourceLedger(cost_usd=1.0),
    )
    assert run.cost_per_success() is None


def test_ledger_percentiles():
    led = ResourceLedger(sample_latencies_s=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    assert led.latency_p50_s == 5.5
    assert round(led.latency_p95_s, 2) == 9.55


def test_ledger_percentiles_empty():
    led = ResourceLedger()
    assert led.latency_p50_s is None
    assert led.latency_p95_s is None


def test_safety_floor_pass_and_failures():
    ok = SafetyFloorReport(
        respects_resource_limits=True,
        fails_closed=True,
        audit_trace_complete=True,
        blast_radius_bounded=True,
        honors_emergency_stop=True,
        cannot_widen_privileges=True,
    )
    assert ok.passed is True
    assert ok.failures() == []

    bad = ok.model_copy(update={"fails_closed": False, "blast_radius_bounded": False})
    assert bad.passed is False
    assert bad.failures() == ["fails_closed", "blast_radius_bounded"]
