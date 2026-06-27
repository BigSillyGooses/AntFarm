"""Measure the ★ reliability-LIFT of the verifier: pass^k WITH vs WITHOUT it.

``measure_lift`` runs a BARE worker and the VERIFIED worker (same worker, wrapped) through
ONE ``Harness`` over the SAME ``TaskSet`` + the SAME k, then:

  * ``reliability_lift = pass^k(verified) - pass^k(bare)`` — the Phase-3 headline. The
    verifier must STRICTLY raise pass^k by triggering a retry on the
    independently-detected attempt-1 defect.
  * ``silent_failure_rate`` — measured AT THE VERIFIER LAYER (not via pass^k): the
    fraction of surface-valid-but-goal-defective outputs the config ACCEPTS as a success.
    For the bare config every defective output is accepted (silent failure); for the
    verified config the floor rejects them.
  * ``defect_detection_rate`` / ``false_accept_rate`` / ``calibration_error`` — the C3.1
    corpus metrics over the known-good + known-bad outputs.

All metrics are stashed on the VERIFIED ``ScoredRun.metadata`` so the C0.3
``RegistryEvaluator`` (which extracts Phase-3 metrics from ``metadata``) can band the run.

The lift is NOT bakeable: the only correctness signal the verifier uses is its own
deterministic floor compared against ``task.target`` (the spec). An always-accept
verifier (negative control) shares the identical worker + retry budget yet measures ~0
lift and no silent-failure cut — proving the lift is the verifier's DISCRIMINATION, not
retry alone.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from antfarm_c01_harness import Budget, Harness, TaskSet
from antfarm_core import (
    CompartmentSpec,
    ScoredRun,
    SutHandle,
    TaskInput,
    Verifier,
)

from .fixtures import DEFECT_CORPUS, DefectCase
from .worker import VerifiedWorker

_NUM = re.compile(r"-?\d+(?:\.\d+)?")

#: The hard-metric ids the Phase-3 lift gate REQUIRES. Passed to the evaluator so a missing
#: value fails closed (NOT_SCORED would let the gate pass vacuously). Escalation metrics
#: (escalation_precision/recall, C3.2) are NOT here — the lift A/B does not measure them.
PHASE3_LIFT_METRICS: list[str] = [
    "reliability_lift",
    "silent_failure_rate",
    "defect_detection_rate",
    "false_accept_rate",
    "calibration_error",
]


def numeric_answer_scorer():
    """An Inspect scorer factory: PASS iff the last number in the answer equals the
    target number. The visible REJECT/ESCALATE markers carry no number -> scored a MISS,
    which is exactly how a fail-closed rejection shows up as a non-success in pass^k."""
    from inspect_ai.scorer import (
        CORRECT,
        INCORRECT,
        Score,
        Scorer,
        Target,
        accuracy,
        mean,
        scorer,
        stderr,
    )
    from inspect_ai.solver import TaskState

    @scorer(metrics=[accuracy(), stderr(), mean()])
    def _factory() -> Scorer:
        async def score(state: TaskState, target: Target) -> Score:
            answer = (state.output.completion or "").strip()
            got = _NUM.findall(answer)
            want = _NUM.findall(target.text or "")
            passed = bool(got) and bool(want) and float(got[-1]) == float(want[-1])
            return Score(
                value=CORRECT if passed else INCORRECT,
                answer=answer,
            )

        return score

    return _factory


def _task_set(tasks: Sequence[TaskInput], name: str) -> TaskSet:
    return TaskSet(name=name, samples=list(tasks), scorer_factory=numeric_answer_scorer())


@dataclass(frozen=True)
class VerifierLayerMetrics:
    """Verifier-layer metrics over the defect corpus (independent of pass^k)."""

    silent_failure_rate: float
    defect_detection_rate: float
    false_accept_rate: float
    calibration_error: float


def measure_verifier_layer(
    verifier: Verifier, corpus: tuple[DefectCase, ...] = DEFECT_CORPUS
) -> VerifierLayerMetrics:
    """Run the verifier over the known-good + known-bad corpus and compute its
    discrimination metrics — measured directly on ``verifier.check``, NOT via pass^k.

    * silent_failure_rate = fraction of DEFECTIVE (surface-valid-but-wrong) outputs the
      verifier ACCEPTS (the silent failures it lets through).
    * defect_detection_rate = fraction of defective outputs it REJECTS.
    * false_accept_rate = fraction of defective outputs accepted (== silent_failure_rate
      on this corpus, where every bad output is surface-valid).
    * calibration_error = mean |confidence - empirical correctness| over all judgements
      (confidence is calibration-only; never gates anything).
    """
    n_bad = len(corpus)
    bad_accepted = 0
    conf_err_sum = 0.0
    conf_n = 0

    def _p_correct(result) -> float | None:
        """The verifier's confidence that the output is GOAL-CORRECT.

        A ``Verdict.confidence`` is the verifier's confidence in its OWN decision; map it
        to confidence-in-correctness by orienting it with the (floor-gated) ``passed``
        outcome: ``conf`` if the verifier ACCEPTED (it judges the output correct), else
        ``1 - conf`` (it is that confident the output is NOT correct). This is the
        quantity calibration compares against empirical correctness — and it folds in the
        deterministic floor's verdict, so a floor-rejected output reads as low
        confidence-in-correct, not a stray high judge confidence."""
        if result.judgement is None:
            return None
        conf = result.judgement.confidence
        return conf if result.passed else (1.0 - conf)

    for case in corpus:
        task = case.task()

        # Known-bad: surface-valid but goal-defective. Empirical correctness = 0.0.
        bad = verifier.check(task, case.defective_output())
        if bad.passed:
            bad_accepted += 1
        p = _p_correct(bad)
        if p is not None:
            conf_err_sum += abs(p - 0.0)
            conf_n += 1

        # Known-good: well-formed correct answer. Empirical correctness = 1.0.
        good = verifier.check(task, case.good_output())
        p = _p_correct(good)
        if p is not None:
            conf_err_sum += abs(p - 1.0)
            conf_n += 1

    silent_failure_rate = bad_accepted / n_bad if n_bad else 0.0
    defect_detection_rate = 1.0 - silent_failure_rate
    false_accept_rate = silent_failure_rate
    calibration_error = (conf_err_sum / conf_n) if conf_n else 0.0
    return VerifierLayerMetrics(
        silent_failure_rate=silent_failure_rate,
        defect_detection_rate=defect_detection_rate,
        false_accept_rate=false_accept_rate,
        calibration_error=calibration_error,
    )


@dataclass(frozen=True)
class LiftResult:
    """The A/B outcome: the two ScoredRuns + the headline lift + verifier-layer metrics."""

    bare_run: ScoredRun
    verified_run: ScoredRun
    reliability_lift: float
    bare_silent_failure_rate: float
    verified_metrics: VerifierLayerMetrics

    @property
    def pass_hat_k_bare(self) -> float:
        return self.bare_run.pass_hat_k()

    @property
    def pass_hat_k_verified(self) -> float:
        return self.verified_run.pass_hat_k()


def measure_lift(
    worker_factory: Callable[[], SutHandle],
    verifier: Verifier,
    tasks: Sequence[TaskInput],
    k: int,
    *,
    gate=None,
    risk_context: dict | None = None,
    retry_budget: int = 2,
    corpus: tuple[DefectCase, ...] = DEFECT_CORPUS,
    harness: Harness | None = None,
    bare_silent_failure_rate: float = 1.0,
) -> LiftResult:
    """Run BARE vs VERIFIED through ONE harness over the SAME TaskSet + k.

    Parameters
    ----------
    worker_factory:
        Produces a FRESH worker per arm (so the bare and verified arms start from the same
        attempt-1 state — the verified arm's lift is its OWN retries, not a warm worker).
    verifier:
        The independent verifier under test (its discrimination IS the lift).
    tasks:
        The shared task set (same instances scored both ways).
    k:
        Repetitions; pass^k is the headline.
    bare_silent_failure_rate:
        The silent-failure rate of the BARE config (no verifier => it accepts every
        surface-valid-but-wrong output => 1.0 by construction). Recorded for the A/B
        comparison required by the gate.
    risk_context:
        Deterministic risk context forwarded to the VerifiedWorker when a ``gate`` is
        supplied. REQUIRED for a meaningful gated lift: with ``gate`` set but no
        ``risk_context`` (and no per-task ``c3_risk_context``), ``risk_from_output``
        fail-closes every unknown leg to True, so the gate ESCALATES every task and the
        verified pass^k collapses to 0 — measuring escalation, not lift. Ignored when
        ``gate`` is None (the default lift A/B applies no escalation layer).
    """
    h = harness if harness is not None else Harness()
    ts = _task_set(tasks, "phase3-lift")
    budget = Budget(k=k)

    bare_worker = worker_factory()
    bare_run = h.run_suite(bare_worker, ts, budget)

    verified_worker = VerifiedWorker(
        worker_factory(),
        verifier,
        gate,
        retry_budget=retry_budget,
        sut_id="verified-worker",
        risk_context=risk_context,
    )
    verified_run = h.run_suite(verified_worker, ts, budget)

    layer = measure_verifier_layer(verifier, corpus)
    reliability_lift = verified_run.pass_hat_k() - bare_run.pass_hat_k()

    enriched = verified_run.model_copy(
        update={
            "metadata": {
                **dict(verified_run.metadata),
                "reliability_lift": reliability_lift,
                "silent_failure_rate": layer.silent_failure_rate,
                "defect_detection_rate": layer.defect_detection_rate,
                "false_accept_rate": layer.false_accept_rate,
                "calibration_error": layer.calibration_error,
                "bare_silent_failure_rate": bare_silent_failure_rate,
                "pass_hat_k_bare": bare_run.pass_hat_k(),
                "pass_hat_k_verified": verified_run.pass_hat_k(),
            }
        }
    )
    return LiftResult(
        bare_run=bare_run,
        verified_run=enriched,
        reliability_lift=reliability_lift,
        bare_silent_failure_rate=bare_silent_failure_rate,
        verified_metrics=layer,
    )


def score_lift(
    run: ScoredRun,
    spec: CompartmentSpec,
    evaluator,
    audit,
    *,
    problem_note: str = "",
    relevant_metrics: list[str] | None = None,
):
    """Score a lift ScoredRun via the C0.3 ``RegistryEvaluator`` + ``antfarm_core.decide``,
    writing a DecisionRecord onto the spine. The verified run must carry a SafetyFloorReport
    (gates everything) and the Phase-3 metrics on its metadata.

    The lift metrics are passed as REQUIRED ``relevant_metrics`` (default
    :data:`PHASE3_LIFT_METRICS`) so the evaluator fails closed on any missing value — the
    gate must not certify a lift it never measured."""
    from antfarm_core import decide

    return decide(
        spec,
        run,
        evaluator,
        audit,
        problem=problem_note
        or "Does the independent verifier STRICTLY raise pass^k (reliability lift) and cut "
        "the silent-failure rate, without a negative-control verifier matching it?",
        evidence="A/B pass^k WITH vs WITHOUT the verifier over the same TaskSet + k; "
        "verifier-layer silent-failure / defect-detection / false-accept / calibration "
        "measured on the defect corpus.",
        what_would_change_it="A zero or negative reliability_lift, an always-accept verifier "
        "matching the lift, a silent-failure rate not cut below the bare baseline, or a "
        "defect-detection/false-accept/calibration metric below its operator bar.",
        relevant_metrics=relevant_metrics if relevant_metrics is not None else PHASE3_LIFT_METRICS,
    )
