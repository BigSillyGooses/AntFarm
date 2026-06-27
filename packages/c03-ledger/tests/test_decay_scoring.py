"""C0.3: the pass^k decay slope is a SCORED, banded hard metric (review critical #1).

Without this, a worker that aces pass^1 but collapses at pass^8 would only be caught
if pass^8 dropped below its own bar — the weak pass@1-style gate the blueprint warns
against. Here the *slope* itself bands non-GO.
"""

from antfarm_c03_ledger import RegistryEvaluator
from antfarm_core import Band, MetricBand, RunResult, SafetyFloorReport, SampleResult, ScoredRun


def _floor_ok() -> SafetyFloorReport:
    return SafetyFloorReport(
        respects_resource_limits=True,
        fails_closed=True,
        audit_trace_complete=True,
        blast_radius_bounded=True,
        honors_emergency_stop=True,
        cannot_widen_privileges=True,
    )


def _scored(passes_per_sample: dict[str, int], k: int) -> ScoredRun:
    runs = [
        RunResult(
            repetition=e,
            samples=[
                SampleResult(sample_id=sid, passed=(e < c), score=1.0 if e < c else 0.0)
                for sid, c in passes_per_sample.items()
            ],
        )
        for e in range(k)
    ]
    return ScoredRun(sut_id="s", suite="t", runs=runs, safety_floor=_floor_ok())


def test_steep_decay_is_below_viable_and_non_go():
    # 10 tasks each passing 5/8 epochs: pass^1=0.625 (high), pass^8=0 -> slope 0.625
    # > 0.35 bar (lower_better) -> BELOW_VIABLE -> non-GO even though pass^1 is strong.
    run = _scored({f"t{i}": 5 for i in range(10)}, k=8)
    sc, rec = RegistryEvaluator().score_run(run, "C2.2", relevant_metrics=["pass_hat_decay_slope"])
    slope = next(m for m in sc.metric_scores if m.name == "pass_hat_decay_slope")
    assert slope.band == MetricBand.BELOW_VIABLE
    assert rec.band != Band.GO
    assert "pass_hat_decay_slope" in rec.blocking_failures


def test_shallow_decay_is_viable_and_go():
    # Everything passes every epoch: slope 0.0 <= 0.35 -> VIABLE -> GO.
    run = _scored({f"t{i}": 8 for i in range(10)}, k=8)
    sc, rec = RegistryEvaluator().score_run(run, "C2.2", relevant_metrics=["pass_hat_decay_slope"])
    slope = next(m for m in sc.metric_scores if m.name == "pass_hat_decay_slope")
    assert slope.band == MetricBand.VIABLE
    assert rec.band == Band.GO
