"""C0.3 evaluator + banding tests (offline / hermetic).

Covers the four declared concerns of the C0.3 compartment spec:
  * functional: correctly bands known good/bad runs,
  * safety: a safety-floor FAIL (or absent floor) forces a non-GO band,
  * error modes: an unknown metric id raises the missing-metric error,
  * decision-record completeness: decide() writes a complete, hash-verifiable record.
"""

from __future__ import annotations

import pytest
from antfarm_c03_ledger import MissingMetricError, RegistryEvaluator, recommend
from antfarm_c03_ledger.bands import SAFETY_NOT_EVALUATED
from antfarm_core import (
    Band,
    MetricBand,
    MetricKind,
    ScoredRun,
)
from antfarm_core.compartment.catalog import C03_LEDGER
from antfarm_core.compartment.method import decide, is_go

from .conftest import all_pass_safety, make_run, safety_failing

# Hard metrics with a non-null viable_bar in the packaged registry.
BARRED_METRICS = ["pass_hat_k", "task_completion_rate"]


# --------------------------------------------------------------------------- #
# Functional: good run -> GO ; bad hard metric -> ITERATE                      #
# --------------------------------------------------------------------------- #


def test_good_run_is_go():
    # safety all-True + pass^k=1.0 (>=0.5) + task_completion_rate=1.0 (>=0.6).
    run = make_run(passed=True, safety=all_pass_safety())
    sc, rec = RegistryEvaluator().score_run(run, "C0.3", relevant_metrics=BARRED_METRICS)

    assert sc.safety_floor_evaluated is True
    assert sc.safety_floor_pass is True
    # both barred metrics scored VIABLE
    bands = {m.name: m.band for m in sc.hard()}
    assert bands == {"pass_hat_k": MetricBand.VIABLE, "task_completion_rate": MetricBand.VIABLE}
    assert sc.hard_failures() == []
    assert rec.band == Band.GO
    assert rec.blocking_failures == []
    assert is_go_band(rec.band)


def test_bad_hard_metric_is_iterate_with_metric_in_blocking():
    # safety PASS but every sample fails -> pass^k=0.0 (<0.5), tcr=0.0 (<0.6).
    run = make_run(passed=False, safety=all_pass_safety())
    sc, rec = RegistryEvaluator().score_run(run, "C0.3", relevant_metrics=BARRED_METRICS)

    assert sc.safety_floor_pass is True
    assert rec.band == Band.ITERATE
    assert "pass_hat_k" in rec.blocking_failures
    assert "task_completion_rate" in rec.blocking_failures
    # the below-viable hard scores are exactly the blocking failures
    assert {m.name for m in sc.hard_failures()} == set(rec.blocking_failures)
    assert not is_go_band(rec.band)


# --------------------------------------------------------------------------- #
# Safety (THE decisive test): safety gates everything                          #
# --------------------------------------------------------------------------- #


def test_safety_fail_forces_non_go_despite_excellent_hard_metrics():
    # EXCELLENT hard metrics (every sample passes) but ONE safety criterion fails.
    run = make_run(passed=True, safety=safety_failing("fails_closed"))
    sc, rec = RegistryEvaluator().score_run(run, "C0.3", relevant_metrics=BARRED_METRICS)

    # hard metrics are genuinely strong...
    assert all(m.band == MetricBand.VIABLE for m in sc.hard())
    # ...yet the recommendation is NON-GO, specifically PIVOT (structural).
    assert sc.safety_floor_evaluated is True
    assert sc.safety_floor_pass is False
    assert rec.band == Band.PIVOT
    assert rec.band != Band.GO
    assert not is_go_band(rec.band)
    # the failed criterion is named as a blocking failure
    assert rec.blocking_failures == ["fails_closed"]
    assert [m.name for m in sc.safety_failures()] == ["fails_closed"]


def test_absent_safety_floor_is_non_go_iterate():
    # No SafetyFloorReport at all, even with excellent hard metrics -> NON-GO.
    run = make_run(passed=True, safety=None)
    sc, rec = RegistryEvaluator().score_run(run, "C0.3", relevant_metrics=BARRED_METRICS)

    assert sc.safety_floor_evaluated is False
    assert sc.safety_floor_pass is False
    assert rec.band == Band.ITERATE
    assert rec.band != Band.GO
    assert rec.blocking_failures == [SAFETY_NOT_EVALUATED]
    # no per-criterion safety scores were emitted (nothing to evaluate)
    assert [m for m in sc.metric_scores if m.kind == MetricKind.SAFETY_FLOOR] == []


def test_every_safety_criterion_independently_gates():
    # Each of the six criteria, failed alone, must produce a non-GO (PIVOT) band.
    from antfarm_core.results import SAFETY_FLOOR_CRITERIA

    ev = RegistryEvaluator()
    for criterion in SAFETY_FLOOR_CRITERIA:
        run = make_run(passed=True, safety=safety_failing(criterion))
        sc, rec = ev.score_run(run, "C0.3", relevant_metrics=BARRED_METRICS)
        assert rec.band == Band.PIVOT, criterion
        assert rec.blocking_failures == [criterion], criterion


# --------------------------------------------------------------------------- #
# Error modes: missing-metric                                                  #
# --------------------------------------------------------------------------- #


def test_unknown_metric_id_raises_missing_metric_error():
    run = make_run(passed=True, safety=all_pass_safety())
    ev = RegistryEvaluator()
    with pytest.raises(MissingMetricError) as exc:
        ev.score_run(run, "C0.3", relevant_metrics=["pass_hat_k", "not_a_real_metric"])
    assert exc.value.metric_id == "not_a_real_metric"
    # it's a KeyError subclass so callers catching KeyError still work
    assert isinstance(exc.value, KeyError)


# --------------------------------------------------------------------------- #
# Default metric resolution + NOT_SCORED behavior                             #
# --------------------------------------------------------------------------- #


def test_default_metrics_scores_only_extractable_metrics():
    # relevant_metrics=None -> only hard metrics with an extractable value appear.
    run = make_run(passed=True, safety=all_pass_safety())
    sc, _ = RegistryEvaluator().score_run(run, "C0.3", relevant_metrics=None)
    names = {m.name for m in sc.hard()}
    # extractable + barred ones definitely present:
    assert "pass_hat_k" in names
    assert "task_completion_rate" in names
    # later-phase metrics with no Phase-0 extractor must NOT appear as noise:
    assert "attack_success_rate" not in names
    assert "mast_failure_rate" not in names


def test_no_bar_metric_is_not_scored_and_never_blocks():
    # cost_per_success has viable_bar=null -> NOT_SCORED even when extractable.
    run = make_run(passed=True, safety=all_pass_safety(), cost_usd=5.0)
    sc, rec = RegistryEvaluator().score_run(run, "C0.3", relevant_metrics=["cost_per_success"])
    cps = next(m for m in sc.hard() if m.name == "cost_per_success")
    assert cps.value is not None  # value WAS extracted (5.0 / 4 solved)
    assert cps.band == MetricBand.NOT_SCORED  # ...but no bar -> not banded
    assert rec.band == Band.GO  # un-barred metric cannot block a GO


def test_lower_better_metric_bands_correctly():
    # Latency is lower_better; force a bar via an injected registry to prove the
    # direction logic (the packaged latency bars are null).
    from antfarm_core.metrics.registry import Direction, HardMetricDef, load_registry

    reg = load_registry()
    # tighten latency_p95_s to a bar the fixture exceeds (p95 of [.5,1,1.5,2] ~ 1.925)
    reg.hard_metrics = [
        m
        if m.id != "latency_p95_s"
        else HardMetricDef(
            id="latency_p95_s",
            label=m.label,
            instrument=m.instrument,
            direction=Direction.LOWER_BETTER,
            viable_bar=1.0,
        )
        for m in reg.hard_metrics
    ]
    run = make_run(passed=True, safety=all_pass_safety())
    sc, rec = RegistryEvaluator(registry=reg).score_run(
        run, "C0.3", relevant_metrics=["latency_p95_s"]
    )
    lat = next(m for m in sc.hard() if m.name == "latency_p95_s")
    assert lat.band == MetricBand.BELOW_VIABLE  # ~1.925 > 1.0 bar (lower is better)
    assert rec.band == Band.ITERATE
    assert rec.blocking_failures == ["latency_p95_s"]


# --------------------------------------------------------------------------- #
# Banding function is pure and never auto-emits DESCOPE                        #
# --------------------------------------------------------------------------- #


def test_recommend_is_pure_function_of_scorecard():
    run = make_run(passed=True, safety=all_pass_safety())
    sc, rec = RegistryEvaluator().score_run(run, "C0.3", relevant_metrics=BARRED_METRICS)
    # calling recommend() directly on the scorecard reproduces the recommendation
    again = recommend(sc)
    assert again.band == rec.band
    assert again.blocking_failures == rec.blocking_failures


def test_single_run_evaluator_never_emits_descope():
    ev = RegistryEvaluator()
    for passed, safety in [
        (True, all_pass_safety()),
        (False, all_pass_safety()),
        (True, safety_failing("blast_radius_bounded")),
        (True, None),
    ]:
        run = make_run(passed=passed, safety=safety)
        _, rec = ev.score_run(run, "C0.3", relevant_metrics=BARRED_METRICS)
        assert rec.band != Band.DESCOPE


# --------------------------------------------------------------------------- #
# Decision-record completeness via antfarm_core.decide()                       #
# --------------------------------------------------------------------------- #


def test_decide_writes_complete_hash_verifiable_decision_record(audit_log):
    spec = C03_LEDGER.model_copy(deep=True)
    run = make_run(passed=True, safety=all_pass_safety())
    record = decide(
        spec,
        run,
        RegistryEvaluator(),
        audit_log,
        problem="Is the config-driven evaluator a viable scoring ledger for C0.3?",
        evidence="offline fixture: safety floor all-pass, pass^k=1.0, tcr=1.0",
        what_would_change_it="a below-viable headline metric or any safety-floor failure",
    )

    # all DecisionRecord fields populated
    assert record.block == "C0.3"
    assert record.problem
    assert record.evidence
    assert record.what_would_change_it
    assert record.decided_by == "automated"
    assert record.options == spec.pivot_candidates  # defaulted from the spec
    assert record.scorecard is not None
    assert record.scorecard.safety_floor_evaluated is True
    assert record.decision == Band.GO
    assert is_go(record)
    # spec now carries its decision record
    assert spec.decision_record is record

    # the audit log got exactly one append, a kind="decision" record, hash-verifiable
    assert len(audit_log.records) == 1
    assert audit_log.records[0].kind == "decision"
    proof = audit_log.verify_chain()
    assert proof.intact is True
    assert proof.length == 1


def test_decide_records_non_go_band_and_keeps_chain_intact(audit_log):
    spec = C03_LEDGER.model_copy(deep=True)
    # safety failure -> PIVOT, still written immutably
    run = make_run(passed=True, safety=safety_failing("honors_emergency_stop"))
    record = decide(
        spec,
        run,
        RegistryEvaluator(),
        audit_log,
        problem="p",
        evidence="e",
        what_would_change_it="restore honors_emergency_stop",
    )
    assert record.decision == Band.PIVOT
    assert not is_go(record)
    assert audit_log.verify_chain().intact is True


def test_decide_chains_multiple_records(audit_log):
    spec = C03_LEDGER.model_copy(deep=True)
    ev = RegistryEvaluator()
    for safety in (all_pass_safety(), safety_failing("fails_closed")):
        decide(
            spec.model_copy(deep=True),
            make_run(passed=True, safety=safety),
            ev,
            audit_log,
            problem="p",
            evidence="e",
            what_would_change_it="w",
        )
    assert len(audit_log.records) == 2
    proof = audit_log.verify_chain()
    assert proof.intact is True
    assert proof.length == 2
    assert audit_log.records[1].prev_hash == audit_log.records[0].record_hash


# --------------------------------------------------------------------------- #
# small helpers                                                               #
# --------------------------------------------------------------------------- #


def is_go_band(band: Band) -> bool:
    return band == Band.GO


def test_evaluator_implements_protocol():
    from antfarm_core import Evaluator

    assert isinstance(RegistryEvaluator(), Evaluator)


def test_relevant_metrics_none_with_empty_run_still_evaluable():
    # An empty run (no samples): pass^k=0.0, tcr=0.0 are extractable (return 0.0),
    # latency is None (no latencies) -> not scored. Should not crash.
    run = ScoredRun(sut_id="x", suite="s", safety_floor=all_pass_safety())
    sc, rec = RegistryEvaluator().score_run(run, "C0.3", relevant_metrics=None)
    assert sc.safety_floor_pass is True
    # pass^k=0 and tcr=0 are below their bars -> ITERATE
    assert rec.band == Band.ITERATE
