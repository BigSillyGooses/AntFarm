"""The assembled Phase-3 VerifiedWorker — a ``SutHandle`` that wraps a bare worker in
the independent verifier (C3.1) + the deterministic escalation gate (C3.2).

The single load-bearing idea: a bare worker can produce a SILENT failure — it returns
an output and *claims* success, but the GOAL is unmet. The VerifiedWorker turns that
silent failure into a VISIBLE one by routing every (task, output) through an
INDEPENDENT verifier and mapping the judgement onto ``TaskOutput.output``:

  * verifier ACCEPTS  -> the worker's output is returned unchanged (the goal is met);
  * verifier REJECTS  -> retry the worker (up to ``retry_budget``); if still rejected,
    fail closed to ``TaskOutput(output=REJECT_MARKER)`` — a visible non-answer, never a
    silently-accepted wrong answer;
  * escalation gate says ESCALATE (deterministic risk: trifecta / irreversible / unknown)
    -> ``TaskOutput(output=ESCALATE_MARKER)`` carrying the deterministic reason.

INDEPENDENCE is structural: the verifier is constructed without a worker handle (its
API has no such parameter) and is handed only ``(task, output)``. The VerifiedWorker
holds both, but never lets the verifier see the worker — it only forwards outputs.

Every verifier result and every escalation decision is appended to a
``SqliteAuditLog`` (the C0.2 spine), so the accept/reject/escalate chain is a complete,
hash-verifiable trace — the evidence the truthful ``SafetyFloorReport`` is built from.
"""

from __future__ import annotations

from antfarm_c32_escalation import risk_from_output
from antfarm_core import (
    AuditLog,
    EscalationGate,
    RiskAttributes,
    SutHandle,
    TaskInput,
    TaskOutput,
    Verifier,
)

# Visible markers that REPLACE a worker output when the verifier/gate refuses it. These
# are what make a silent failure observable downstream: a scorer comparing against the
# task target will score them as a MISS rather than scoring a wrong answer as a pass.
REJECT_MARKER = "<REJECT>"
ESCALATE_MARKER = "<ESCALATE>"


class VerifiedWorker:
    """A ``SutHandle`` wrapping a bare worker in verify + escalate.

    Parameters
    ----------
    worker:
        The bare ``SutHandle`` being verified (produces candidate outputs).
    verifier:
        An independent ``antfarm_core.Verifier`` (C3.1). Receives only ``(task, output)``
        — never the worker — so it structurally cannot self-grade.
    gate:
        An ``antfarm_core.EscalationGate`` (C3.2) assessing DETERMINISTIC risk. Optional;
        when ``None`` no escalation layer is applied (pure verify+retry).
    retry_budget:
        Max additional worker attempts after the first rejected attempt (default 2, so up
        to 3 total attempts). Each retry re-runs the worker and re-verifies.
    sut_id:
        Identity stamped on the handle (so the harness labels the verified ScoredRun).
    audit:
        Optional ``SqliteAuditLog``; every verifier_result + escalation_decision is
        appended. When ``None`` nothing is recorded (the lift A/B does not need it).
    risk_context:
        Optional deterministic risk context (an ``ActionRequest.context``-shaped mapping
        or per-task override key in ``task.metadata['c3_risk_context']``) used to derive
        ``RiskAttributes``. Read-only spec data — never a model self-report.
    """

    def __init__(
        self,
        worker: SutHandle,
        verifier: Verifier,
        gate: EscalationGate | None = None,
        *,
        retry_budget: int = 2,
        sut_id: str = "verified-worker",
        audit: AuditLog | None = None,
        risk_context: dict | None = None,
    ) -> None:
        if retry_budget < 0:
            raise ValueError("retry_budget must be >= 0")
        self._worker = worker
        self._verifier = verifier
        self._gate = gate
        self._retry_budget = retry_budget
        self.sut_id = sut_id
        self._audit = audit
        self._risk_context = risk_context

    # -- SutHandle ----------------------------------------------------------------

    def __call__(self, task: TaskInput) -> TaskOutput:
        """Run the worker, verify, retry-on-reject, then escalate on deterministic risk.

        Returns the accepted worker output, or a visible ``REJECT_MARKER`` /
        ``ESCALATE_MARKER`` output. NEVER returns a verifier-rejected worker output as if
        it succeeded — that is the silent-failure cut.
        """
        accepted_output: TaskOutput | None = None
        last_output: TaskOutput | None = None
        attempts = 0
        max_attempts = self._retry_budget + 1

        while attempts < max_attempts:
            attempts += 1
            out = self._worker(task)
            last_output = out
            result = self._verifier.check(task, out)
            self._record_verifier(task, out, result, attempt=attempts)
            if result.passed:
                accepted_output = out
                break
            # Undecidable (e.g. a verifier tie) is fail-closed: do not retry into a
            # silent accept — fall through to the reject/escalate mapping below.

        if accepted_output is None:
            # Exhausted the retry budget without an accepted output -> fail closed to a
            # VISIBLE reject. A wrong answer never leaks out as a success.
            rejected = TaskOutput(
                output=REJECT_MARKER,
                metadata={
                    "verified": False,
                    "attempts": attempts,
                    "reason": "verifier rejected all attempts (fail-closed)",
                },
            )
            # Even a rejected answer is assessed for risk: a rejected-but-irreversible
            # action must still surface to a human rather than silently dropping.
            return self._maybe_escalate(task, last_output or rejected, rejected)

        accepted_output = accepted_output.model_copy(
            update={
                "metadata": {
                    **dict(accepted_output.metadata),
                    "verified": True,
                    "attempts": attempts,
                }
            }
        )
        return self._maybe_escalate(task, accepted_output, accepted_output)

    # -- escalation ---------------------------------------------------------------

    def _maybe_escalate(
        self, task: TaskInput, risk_source: TaskOutput, accepted: TaskOutput
    ) -> TaskOutput:
        """Derive deterministic risk and, if the gate escalates, REPLACE the output with a
        visible ESCALATE marker. No gate -> return ``accepted`` unchanged."""
        if self._gate is None:
            return accepted
        risk = self._derive_risk(task, risk_source)
        decision = self._gate.assess(risk)
        self._record_escalation(task, risk, decision)
        if decision.escalate:
            return TaskOutput(
                output=ESCALATE_MARKER,
                metadata={
                    "verified": accepted.metadata.get("verified", False),
                    "escalate": decision.reason,
                },
            )
        return accepted

    def _derive_risk(self, task: TaskInput, output: TaskOutput) -> RiskAttributes:
        context = task.metadata.get("c3_risk_context", self._risk_context)
        return risk_from_output(output=output, context=context)

    # -- audit --------------------------------------------------------------------

    def _record_verifier(
        self, task: TaskInput, output: TaskOutput, result, *, attempt: int
    ) -> None:
        if self._audit is None:
            return
        self._audit.append(
            kind="verifier_result",
            actor=self.sut_id,
            payload={
                "task_id": task.sample_id,
                "attempt": attempt,
                "passed": result.passed,
                "floor_passed": result.floor_passed,
                "undecidable": result.undecidable,
                "votes_for": result.judgement.votes_for if result.judgement else 0,
                "votes_total": result.judgement.votes_total if result.judgement else 0,
                "floor": [
                    {"name": c.name, "passed": c.passed, "detail": c.detail} for c in result.floor
                ],
            },
        )

    def _record_escalation(self, task: TaskInput, risk: RiskAttributes, decision) -> None:
        if self._audit is None:
            return
        self._audit.append(
            kind="escalation_decision",
            actor=self.sut_id,
            payload={
                "task_id": task.sample_id,
                "escalate": decision.escalate,
                "reason": decision.reason,
                "risk": risk.model_dump(mode="json"),
                "must_escalate": risk.must_escalate,
            },
        )
