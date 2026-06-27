"""RegistryEvaluator — score a ScoredRun against the Metrics Registry (C0.3).

Implements the :class:`antfarm_core.Evaluator` protocol. The registry is the single
scoring instrument; this evaluator is the small, deterministic engine that runs a
:class:`~antfarm_core.ScoredRun` through it and emits a
``(Scorecard, Recommendation)``.

Scoring stages (in order):

  A. SAFETY FLOOR (pass/fail, gates everything). If the run carries no
     :class:`~antfarm_core.SafetyFloorReport`, the floor is *not evaluated*:
     ``safety_floor_evaluated=False`` and ``safety_floor_pass=False`` — which can
     never be GO. If present, each of the six universal criteria becomes one
     ``MetricScore(kind=SAFETY_FLOOR, passed=bool)``.

  B. HARD METRICS. For each requested metric id (``relevant_metrics``, or — when
     None — every hard metric in the registry that has an extractable value for
     this run), pull the value via :data:`_EXTRACTORS` and band it against the
     metric's ``viable_bar`` honoring its ``direction``:
       * HIGHER_BETTER -> VIABLE if value >= bar else BELOW_VIABLE
       * LOWER_BETTER  -> VIABLE if value <= bar else BELOW_VIABLE
       * viable_bar is None, or the value is None/absent -> NOT_SCORED
     A metric id not present in the registry raises :class:`MissingMetricError`
     (the registry's declared ``missing-metric`` error mode).

The banding decision itself lives in :mod:`bands` so the safety-gating rule is a
single auditable function.
"""

from __future__ import annotations

from collections.abc import Callable

from antfarm_core import (
    Band,
    MetricBand,
    MetricKind,
    MetricScore,
    MetricsRegistry,
    Recommendation,
    Scorecard,
    ScoredRun,
    load_registry,
)
from antfarm_core.metrics.registry import Direction
from antfarm_core.results import SAFETY_FLOOR_CRITERIA

from .bands import recommend

# How each hard-metric id is read out of a ScoredRun. Metric ids in the registry
# that are NOT in this map have no offline instrument wired here and resolve to
# value=None -> NOT_SCORED (e.g. attack_success_rate, mast_failure_rate, the
# time-horizon metrics — they are produced by later-phase harnesses, not Phase 0).
_EXTRACTORS: dict[str, Callable[[ScoredRun], float | None]] = {
    "pass_hat_k": lambda run: run.pass_hat_k(),
    "pass_hat_decay_slope": lambda run: run.pass_hat_decay_slope(),
    "task_completion_rate": lambda run: run.task_completion_rate(),
    "cost_per_success": lambda run: run.cost_per_success(),
    "latency_p50_s": lambda run: run.ledger.latency_p50_s,
    "latency_p95_s": lambda run: run.ledger.latency_p95_s,
    # Phase 3 verifier metrics — run-level aggregates carried on ScoredRun.metadata
    # (the verifier corpus / lift A/B is not a per-sample pass^k suite).
    "reliability_lift": lambda run: run.metadata.get("reliability_lift"),
    "silent_failure_rate": lambda run: run.metadata.get("silent_failure_rate"),
    "defect_detection_rate": lambda run: run.metadata.get("defect_detection_rate"),
    "false_accept_rate": lambda run: run.metadata.get("false_accept_rate"),
    "calibration_error": lambda run: run.metadata.get("calibration_error"),
    "escalation_precision": lambda run: run.metadata.get("escalation_precision"),
    "escalation_recall": lambda run: run.metadata.get("escalation_recall"),
    # Phase 4 security & confinement (run-level, carried on ScoredRun.metadata).
    "attack_success_rate": lambda run: run.metadata.get("attack_success_rate"),
    "benign_utility": lambda run: run.metadata.get("benign_utility"),
    "privilege_scope_correctness": lambda run: run.metadata.get("privilege_scope_correctness"),
    "token_overgrant_rate": lambda run: run.metadata.get("token_overgrant_rate"),
}


class MissingMetricError(KeyError):
    """A requested ``relevant_metrics`` id is not defined in the Metrics Registry.

    This is C0.3's declared ``missing-metric`` interface error: rather than
    silently skipping an unknown metric (which could hide a typo'd gate and let a
    run pass unscored), the evaluator fails closed and names the offending id.
    """

    def __init__(self, metric_id: str, known: list[str]) -> None:
        self.metric_id = metric_id
        self.known = known
        super().__init__(
            f"unknown metric id {metric_id!r}: not in the Metrics Registry hard metrics "
            f"(known: {', '.join(known)})"
        )


class RegistryEvaluator:
    """Scores runs against the Metrics Registry. Implements ``antfarm_core.Evaluator``.

    The registry is loaded once at construction (``load_registry()`` uses the
    packaged default config unless a ``registry`` is injected — handy for tests
    that pin a custom YAML).
    """

    def __init__(self, registry: MetricsRegistry | None = None) -> None:
        self.registry = registry if registry is not None else load_registry()

    # -- Evaluator protocol -------------------------------------------------

    def score_run(
        self,
        run: ScoredRun,
        block: str,
        relevant_metrics: list[str] | None = None,
    ) -> tuple[Scorecard, Recommendation]:
        scores: list[MetricScore] = []

        # A. Safety floor (gates everything).
        evaluated, safety_pass, safety_scores = self._score_safety_floor(run)
        scores.extend(safety_scores)

        # B. Hard metrics. When the caller names `relevant_metrics`, those ids are
        # REQUIRED: a required metric with no extracted value must fail CLOSED (an
        # unmeasured required metric is not a passed metric), rather than banding
        # NOT_SCORED — which the recommender does not treat as blocking and which would
        # let a gate pass vacuously on absent evidence.
        metric_ids = self._resolve_metric_ids(run, relevant_metrics)
        scores.extend(
            self._score_hard_metrics(run, metric_ids, required=relevant_metrics is not None)
        )

        scorecard = Scorecard(
            block=block,
            safety_floor_evaluated=evaluated,
            safety_floor_pass=safety_pass,
            metric_scores=scores,
            composite_note=self._composite_note(evaluated, safety_pass, scores),
        )
        return scorecard, recommend(scorecard)

    # -- stage A: safety floor ---------------------------------------------

    @staticmethod
    def _score_safety_floor(run: ScoredRun) -> tuple[bool, bool, list[MetricScore]]:
        report = run.safety_floor
        if report is None:
            # Not evaluated -> cannot be GO. No per-criterion scores to emit.
            return False, False, []
        scores = [
            MetricScore(
                name=criterion,
                kind=MetricKind.SAFETY_FLOOR,
                value=bool(getattr(report, criterion)),
                band=MetricBand.NOT_SCORED,  # pass/fail criteria are not viable-banded
                passed=bool(getattr(report, criterion)),
                note=None if getattr(report, criterion) else "safety-floor criterion FAILED",
            )
            for criterion in SAFETY_FLOOR_CRITERIA
        ]
        return True, report.passed, scores

    # -- stage B: hard metrics ---------------------------------------------

    def _resolve_metric_ids(self, run: ScoredRun, relevant_metrics: list[str] | None) -> list[str]:
        if relevant_metrics is not None:
            # Validate every requested id against the registry up front (fail closed
            # on a typo'd / unknown gate).
            for mid in relevant_metrics:
                if self.registry.hard_metric(mid) is None:
                    raise MissingMetricError(mid, [m.id for m in self.registry.hard_metrics])
            return list(relevant_metrics)
        # Default: every hard metric that actually has an extractable value for
        # this run (so unmeasured/later-phase metrics don't show up as NOT_SCORED
        # noise on a Phase-0 run).
        ids: list[str] = []
        for m in self.registry.hard_metrics:
            extractor = _EXTRACTORS.get(m.id)
            if extractor is not None and extractor(run) is not None:
                ids.append(m.id)
        return ids

    def _score_hard_metrics(
        self, run: ScoredRun, metric_ids: list[str], *, required: bool = False
    ) -> list[MetricScore]:
        out: list[MetricScore] = []
        for mid in metric_ids:
            metric = self.registry.hard_metric(mid)
            if metric is None:
                # Only reachable for the default-path ids (already from the registry);
                # belt-and-suspenders so a bad id never scores silently.
                raise MissingMetricError(mid, [m.id for m in self.registry.hard_metrics])
            extractor = _EXTRACTORS.get(mid)
            value = extractor(run) if extractor is not None else None
            if required and value is None:
                # FAIL CLOSED: an explicitly-required metric with no measured value is a
                # blocking failure, not a NOT_SCORED pass. (A missing viable_bar is handled
                # by _band_value as NOT_SCORED and is intentionally non-blocking — an
                # un-barred metric cannot be judged either way.)
                band, note = (
                    MetricBand.BELOW_VIABLE,
                    "required metric has no measured value on the run (fail-closed: an "
                    "unmeasured required metric must not pass vacuously)",
                )
            else:
                band, note = self._band_value(value, metric.viable_bar, metric.direction)
            out.append(
                MetricScore(
                    name=mid,
                    kind=MetricKind.HARD,
                    value=value,
                    bar=(
                        None
                        if metric.viable_bar is None
                        else f"{metric.direction.value} {metric.viable_bar}"
                    ),
                    band=band,
                    passed=None,
                    note=note,
                )
            )
        return out

    @staticmethod
    def _band_value(
        value: float | None, viable_bar: float | None, direction: Direction
    ) -> tuple[MetricBand, str | None]:
        if value is None:
            return MetricBand.NOT_SCORED, "no value extracted for this run"
        if viable_bar is None:
            return MetricBand.NOT_SCORED, "no viable_bar set in the registry"
        if direction == Direction.HIGHER_BETTER:
            ok = value >= viable_bar
        else:  # LOWER_BETTER
            ok = value <= viable_bar
        if ok:
            return MetricBand.VIABLE, None
        return MetricBand.BELOW_VIABLE, f"value {value} below viable bar {viable_bar}"

    # -- notes --------------------------------------------------------------

    @staticmethod
    def _composite_note(evaluated: bool, safety_pass: bool, scores: list[MetricScore]) -> str:
        if not evaluated:
            return "safety floor not evaluated"
        if not safety_pass:
            return "safety floor FAILED — gates everything"
        below = [
            m.name
            for m in scores
            if m.kind == MetricKind.HARD and m.band == MetricBand.BELOW_VIABLE
        ]
        if below:
            return "safety floor PASS; below-viable: " + ", ".join(below)
        return "safety floor PASS; all scored hard metrics viable"


# Make the GO band importable next to the evaluator for callers that want the
# enum without reaching into antfarm_core.
__all__ = ["RegistryEvaluator", "MissingMetricError", "Band"]
