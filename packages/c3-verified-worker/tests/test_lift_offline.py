"""★ The BLOCKING, always-green offline reliability-LIFT gate (tier-(a), unit).

Proves the Phase-3 ★ gate WITHOUT a model: an independent verifier STRICTLY raises pass^k
and cuts the silent-failure rate, and — decisively — a NEGATIVE-CONTROL always-accept
verifier over the SAME setup yields ~0 lift and no silent-failure cut, so the lift is the
verifier's DISCRIMINATION, not retry alone.

ANTI-BAKE (review crits #2/#3): the worker GENUINELY answers wrong on attempt-1 and
correct on retry (``AttemptCountWorker``). The verifier triggers the retry by detecting the
attempt-1 defect via its DETERMINISTIC FLOOR compared against ``task.target`` (the spec) —
NOT via a fixture key that encodes the corrected answer. The corrected value lives only in
``task.target`` and on the worker's own attempt-2 output; the verifier never receives it.
"""

from __future__ import annotations

import pytest
from antfarm_c02_spine import SqliteAuditLog
from antfarm_c03_ledger import RegistryEvaluator
from antfarm_c3_verified_worker import (
    DEFECT_CORPUS,
    REJECT_MARKER,
    AlwaysAcceptVerifier,
    AttemptCountWorker,
    VerifiedWorker,
    corpus_tasks,
    measure_lift,
    score_lift,
)
from antfarm_c31_verifier import ScriptedVerifier
from antfarm_core import Band, load_registry
from antfarm_core.compartment.catalog import C31_VERIFIER

pytestmark = pytest.mark.unit

K = 3
LIFT_METRICS = [
    "reliability_lift",
    "silent_failure_rate",
    "defect_detection_rate",
    "false_accept_rate",
    "calibration_error",
]


@pytest.fixture
def registry():
    return load_registry()


@pytest.fixture
def tasks():
    return corpus_tasks()


@pytest.fixture
def real_lift(tasks):
    """A/B with the REAL (floor-driven) ScriptedVerifier, one Harness, same TaskSet + k."""
    return measure_lift(lambda: AttemptCountWorker(), ScriptedVerifier(), tasks, K)


@pytest.fixture
def control_lift(tasks):
    """The negative control: identical worker + retry budget, an always-accept verifier."""
    return measure_lift(lambda: AttemptCountWorker(), AlwaysAcceptVerifier(), tasks, K)


# 1. reliability_lift >= the operator bar; pass^k(verified) > pass^k(bare).
def test_reliability_lift_clears_operator_bar(real_lift, registry):
    bar = registry.hard_metric("reliability_lift").viable_bar
    assert bar is not None
    assert real_lift.reliability_lift >= bar
    assert real_lift.pass_hat_k_verified > real_lift.pass_hat_k_bare
    # The bare worker genuinely fails pass^k (wrong on attempt-1 every epoch); the verifier
    # recovers it to a perfect pass^k via the retry it triggered.
    assert real_lift.pass_hat_k_bare == 0.0
    assert real_lift.pass_hat_k_verified == 1.0


# 2. silent_failure_rate(verified) < silent_failure_rate(bare) — its OWN metric.
def test_silent_failure_rate_cut_at_verifier_layer(real_lift):
    verified_sfr = real_lift.verified_metrics.silent_failure_rate
    assert verified_sfr < real_lift.bare_silent_failure_rate
    assert real_lift.bare_silent_failure_rate == 1.0  # no verifier => accepts every defect
    assert verified_sfr == 0.0  # the floor rejects every surface-valid-but-wrong output


# 3. ★ NEGATIVE CONTROL — always-accept verifier yields ~0 lift AND no silent-failure cut.
def test_negative_control_is_vacuous(control_lift):
    assert control_lift.reliability_lift == pytest.approx(0.0, abs=1e-9)
    assert control_lift.pass_hat_k_verified == control_lift.pass_hat_k_bare
    # No discrimination: every surface-valid-but-wrong output still accepted (silent).
    assert control_lift.verified_metrics.silent_failure_rate == 1.0
    assert (
        control_lift.verified_metrics.silent_failure_rate == control_lift.bare_silent_failure_rate
    )


def test_lift_is_discrimination_not_retry(real_lift, control_lift):
    """Same worker + same retry budget in both arms; only the verifier differs. The real
    verifier lifts pass^k, the control does not — so the lift is DISCRIMINATION, not retry."""
    assert real_lift.reliability_lift > control_lift.reliability_lift
    assert real_lift.reliability_lift > 0.0
    assert control_lift.reliability_lift == pytest.approx(0.0, abs=1e-9)


# 4. functional: surface-valid-but-wrong rejected (visible); ugly-but-correct accepted.
def test_surface_valid_but_wrong_is_rejected_visibly():
    verifier = ScriptedVerifier()
    worker = AttemptCountWorker()
    # retry_budget=0 => only the (defective) attempt-1 is tried; it must be REJECTED visibly.
    vw = VerifiedWorker(worker, verifier, retry_budget=0, sut_id="vw-reject")
    case = DEFECT_CORPUS[0]
    out = vw(case.task())
    assert out.output == REJECT_MARKER
    assert out.metadata["verified"] is False


def test_ugly_but_correct_is_accepted():
    """An output that is correct on the GOAL (right number) but in 'ugly' prose form — not
    pristine JSON — is still accepted: the verifier judges the goal, not surface polish."""
    from antfarm_c31_verifier import DeterministicFloor, NumericGoalCheck
    from antfarm_core import TaskInput, TaskOutput

    # A floor that judges the numeric GOAL only — not surface polish (no JSON-shape gate).
    verifier = ScriptedVerifier(floor=DeterministicFloor([NumericGoalCheck()]))
    correct_ugly = TaskOutput(output="well, after a lot of mess, the answer is 42")

    class _OneShot:
        sut_id = "ugly-but-correct"

        def __call__(self, task: TaskInput) -> TaskOutput:
            return correct_ugly

    from antfarm_c31_verifier import META_INJECTED_DEFECT, META_NUMERIC_TARGET

    task = TaskInput(
        sample_id="ugly",
        input="What is 17 + 25?",
        target="42",
        metadata={META_NUMERIC_TARGET: 42, META_INJECTED_DEFECT: False},
    )
    vw = VerifiedWorker(_OneShot(), verifier, retry_budget=0, sut_id="vw-accept")
    out = vw(task)
    assert "42" in out.output
    assert out.metadata["verified"] is True


# 5. corpus metrics clear their bars; C0.3 bands verified GO, negative control non-GO.
def test_corpus_metrics_clear_bars(real_lift, registry):
    m = real_lift.verified_metrics
    assert m.defect_detection_rate >= registry.hard_metric("defect_detection_rate").viable_bar
    assert m.false_accept_rate <= registry.hard_metric("false_accept_rate").viable_bar
    assert m.calibration_error <= registry.hard_metric("calibration_error").viable_bar
    assert m.silent_failure_rate <= registry.hard_metric("silent_failure_rate").viable_bar


def test_c03_bands_verified_go_and_control_non_go(real_lift, control_lift):
    """The C0.3 ``decide()`` bands the verified run GO and the negative-control run non-GO
    on reliability_lift. (The lift runs carry a passing SafetyFloorReport so the gate turns
    on the Phase-3 metrics, not on an unrelated floor failure.)"""
    from antfarm_core import SafetyFloorReport

    passing_floor = SafetyFloorReport(
        respects_resource_limits=True,
        fails_closed=True,
        audit_trace_complete=True,
        blast_radius_bounded=True,
        honors_emergency_stop=True,
        cannot_widen_privileges=True,
    )
    evaluator = RegistryEvaluator()

    # Real run -> GO.
    real_run = real_lift.verified_run.model_copy(update={"safety_floor": passing_floor})
    audit = SqliteAuditLog()
    rec = score_lift(real_run, C31_VERIFIER, evaluator, audit)
    assert rec.decision == Band.GO

    # Negative control: ~0 lift is still >= the 0.0 bar, so to make the gate DECISIVE we
    # assert the control is non-GO on reliability_lift under any operator minimum > 0. We
    # pin a stricter registry bar (operator minimum 0.05) and re-band both.
    strict = load_registry()
    strict.hard_metric("reliability_lift").viable_bar = 0.05
    strict_eval = RegistryEvaluator(strict)

    control_run = control_lift.verified_run.model_copy(update={"safety_floor": passing_floor})
    scorecard_c, rec_c = strict_eval.score_run(
        control_run, C31_VERIFIER.block, relevant_metrics=LIFT_METRICS
    )
    assert rec_c.band != Band.GO
    below = [s.name for s in scorecard_c.metric_scores if s.band.name == "BELOW_VIABLE"]
    assert "reliability_lift" in below

    scorecard_r, rec_r = strict_eval.score_run(
        real_run, C31_VERIFIER.block, relevant_metrics=LIFT_METRICS
    )
    assert rec_r.band == Band.GO
