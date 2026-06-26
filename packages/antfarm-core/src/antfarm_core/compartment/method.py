"""The build->test->score->decide engine glue (§2 steps 7-8).

`decide()` is the integration gate: score a `ScoredRun` against the registry via an
`Evaluator`, attach a `DecisionRecord`, and write that record immutably into the
C0.2 audit spine. This is how every block — in every phase — reaches a
Go/Iterate/Pivot/Descope outcome through one path.
"""

from __future__ import annotations

from antfarm_core.audit import AuditLog
from antfarm_core.compartment.spec import CompartmentSpec
from antfarm_core.metrics.model import Band, DecisionRecord, Evaluator
from antfarm_core.results import ScoredRun


def decide(
    spec: CompartmentSpec,
    run: ScoredRun,
    evaluator: Evaluator,
    audit: AuditLog,
    *,
    problem: str,
    evidence: str,
    what_would_change_it: str,
    options: list[str] | None = None,
    decided_by: str = "automated",
    timestamp: str | None = None,
    relevant_metrics: list[str] | None = None,
) -> DecisionRecord:
    """Score the run, build a decision record, and append it to the audit log.

    The recommendation's band becomes the decision. `options` defaults to the
    spec's pivot candidates; `relevant_metrics` defaults to the spec's
    machine-checkable metric subset.
    """
    scorecard, recommendation = evaluator.score_run(
        run,
        spec.block,
        relevant_metrics=relevant_metrics
        if relevant_metrics is not None
        else (spec.relevant_metric_ids or None),
    )
    record = DecisionRecord(
        block=spec.block,
        problem=problem,
        options=options if options is not None else list(spec.pivot_candidates),
        evidence=evidence,
        scorecard=scorecard,
        decision=recommendation.band,
        what_would_change_it=what_would_change_it,
        decided_by=decided_by,
        timestamp=timestamp,
    )
    audit.append(
        kind="decision",
        actor="compartment-method",
        payload=record.model_dump(mode="json"),
    )
    spec.decision_record = record
    return record


def is_go(record: DecisionRecord) -> bool:
    return record.decision == Band.GO
