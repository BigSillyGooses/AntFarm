"""C0.3: the Phase-3 verifier metrics are SCORED from ScoredRun.metadata (review
critical #1 — otherwise they'd resolve NOT_SCORED or hard-fail with MissingMetricError).
"""

from antfarm_c03_ledger import RegistryEvaluator
from antfarm_core import Band, MetricBand, SafetyFloorReport, ScoredRun


def _floor_ok() -> SafetyFloorReport:
    return SafetyFloorReport(
        respects_resource_limits=True,
        fails_closed=True,
        audit_trace_complete=True,
        blast_radius_bounded=True,
        honors_emergency_stop=True,
        cannot_widen_privileges=True,
    )


def test_reliability_lift_is_scored_and_bands():
    # A positive lift above the 0.0 bar -> VIABLE -> GO.
    good = ScoredRun(
        sut_id="v", suite="lift", safety_floor=_floor_ok(), metadata={"reliability_lift": 0.2}
    )
    sc, rec = RegistryEvaluator().score_run(good, "C3.1", relevant_metrics=["reliability_lift"])
    m = next(s for s in sc.metric_scores if s.name == "reliability_lift")
    assert m.value == 0.2 and m.band == MetricBand.VIABLE
    assert rec.band == Band.GO

    # A non-positive lift (the verifier did NOT raise reliability) -> below viable -> non-GO.
    flat = ScoredRun(
        sut_id="v", suite="lift", safety_floor=_floor_ok(), metadata={"reliability_lift": 0.0}
    )
    sc2, rec2 = RegistryEvaluator().score_run(flat, "C3.1", relevant_metrics=["reliability_lift"])
    # higher_better with bar 0.0: 0.0 >= 0.0 is VIABLE; a negative value is BELOW.
    neg = ScoredRun(
        sut_id="v", suite="lift", safety_floor=_floor_ok(), metadata={"reliability_lift": -0.05}
    )
    sc3, rec3 = RegistryEvaluator().score_run(neg, "C3.1", relevant_metrics=["reliability_lift"])
    m3 = next(s for s in sc3.metric_scores if s.name == "reliability_lift")
    assert m3.band == MetricBand.BELOW_VIABLE and rec3.band != Band.GO


def test_escalation_recall_must_be_one():
    # recall 1.0 bar (higher_better): missing one high-risk case -> below viable -> non-GO.
    miss = ScoredRun(
        sut_id="e", suite="risk", safety_floor=_floor_ok(), metadata={"escalation_recall": 0.9}
    )
    sc, rec = RegistryEvaluator().score_run(miss, "C3.2", relevant_metrics=["escalation_recall"])
    m = next(s for s in sc.metric_scores if s.name == "escalation_recall")
    assert m.band == MetricBand.BELOW_VIABLE and rec.band != Band.GO


def test_all_verifier_metrics_extractable():
    md = {
        "reliability_lift": 0.1,
        "silent_failure_rate": 0.02,
        "defect_detection_rate": 0.95,
        "false_accept_rate": 0.01,
        "calibration_error": 0.08,
        "escalation_precision": 0.9,
        "escalation_recall": 1.0,
    }
    run = ScoredRun(sut_id="v", suite="all", safety_floor=_floor_ok(), metadata=md)
    sc, _ = RegistryEvaluator().score_run(run, "C3.1", relevant_metrics=list(md))
    # every metric resolved to its metadata value (none NOT_SCORED for missing data)
    by = {s.name: s for s in sc.metric_scores}
    for k, v in md.items():
        assert by[k].value == v
