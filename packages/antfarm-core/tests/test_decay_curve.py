"""C0-core: the pass^k decay curve + slope — the instrument the Phase-2 gate bands.

The headline reliability story is worst-case consistency: a worker can ace pass^1
yet collapse at pass^k. These tests pin that the curve + slope make that shape
*measurable*, and that pass^1 == task_completion_rate and pass^k == pass_hat_k().
"""

from antfarm_core import RunResult, SampleResult, ScoredRun


def _scored(passes_per_sample: dict[str, int], k: int) -> ScoredRun:
    """Build a ScoredRun where each sample passes in exactly `passes_per_sample[id]`
    of the `k` epochs (the first that-many epochs, deterministically)."""
    runs = []
    for epoch in range(k):
        samples = [
            SampleResult(sample_id=sid, passed=(epoch < c), score=1.0 if epoch < c else 0.0)
            for sid, c in passes_per_sample.items()
        ]
        runs.append(RunResult(repetition=epoch, samples=samples))
    return ScoredRun(sut_id="s", suite="t", runs=runs)


def test_curve_endpoints_match_scalar_metrics():
    # 4 tasks, k=4: pass counts 4,3,2,0.
    run = _scored({"a": 4, "b": 3, "c": 2, "d": 0}, k=4)
    curve = run.pass_hat_curve()
    assert set(curve) == {1, 2, 3, 4}
    # pass^1 == mean accuracy == task_completion_rate
    assert abs(curve[1] - run.task_completion_rate()) < 1e-12
    # pass^1 = (4+3+2+0)/4 / 4 tasks = (1.0+0.75+0.5+0.0)/4 = 0.5625
    assert abs(curve[1] - 0.5625) < 1e-12
    # pass^k (k=4) == pass_hat_k(): only task 'a' passed all 4 -> 1/4
    assert abs(curve[4] - run.pass_hat_k()) < 1e-12
    assert abs(curve[4] - 0.25) < 1e-12
    # monotone non-increasing
    vals = [curve[j] for j in range(1, 5)]
    assert all(vals[i] >= vals[i + 1] - 1e-12 for i in range(len(vals) - 1))


def test_reliable_worker_flat_curve_zero_slope():
    run = _scored({"a": 8, "b": 8, "c": 8}, k=8)  # everything passes every epoch
    curve = run.pass_hat_curve()
    assert all(abs(curve[j] - 1.0) < 1e-12 for j in curve)
    assert run.pass_hat_decay_slope() == 0.0


def test_flaky_worker_steep_decay_detected():
    """The cliff: high pass^1 but collapsing pass^8 -> large decay slope."""
    # 10 tasks each passing 5 of 8 epochs: pass^1 = 5/8 = 0.625 (high), but
    # pass^8 = C(5,8)/C(8,8) = 0 -> slope ~ 0.625 (steep).
    run = _scored({f"t{i}": 5 for i in range(10)}, k=8)
    curve = run.pass_hat_curve()
    assert abs(curve[1] - 0.625) < 1e-9
    assert curve[8] == 0.0
    slope = run.pass_hat_decay_slope()
    assert abs(slope - 0.625) < 1e-9
    # This is the τ-bench cliff: pass^1 > 0.6 but pass^8 collapses.
    assert curve[1] > 0.6 and curve[8] < 0.25


def test_decay_slope_zero_for_k_lt_2():
    run = _scored({"a": 1}, k=1)
    assert run.pass_hat_decay_slope() == 0.0
    assert ScoredRun(sut_id="s", suite="t").pass_hat_decay_slope() == 0.0
