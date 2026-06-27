"""ScriptedVerifier — an offline, NO-MODEL ``Verifier``.

Used for two things the GenRM cannot do offline/deterministically:
  * the always-green tier (a verifier that passes anything the floor passes), and
  * a CONTROLLABLE verifier for the reliability-lift A/B (C0.3): its generative
    judgement is driven by an injected ground-truth defect signal rather than a model,
    so an experiment can dial the verifier's correctness exactly.

It still honours the two structural invariants:
  * the ``DeterministicFloor`` is a HARD pre-gate (floor failure -> passed=False); and
  * it takes only ``(task, output)`` — no worker handle, no self-grade.

The "generative" verdict is derived deterministically: a task carries an injected
defect signal in ``task.metadata`` (the ground truth for an experiment), and the
scripted judge votes accordingly. This stands in for the model so the surrounding
floor+vote+escalation plumbing can be exercised with zero network and zero flake.
"""

from __future__ import annotations

from antfarm_core import TaskInput, TaskOutput, Verdict, VerifierResult

from antfarm_c31_verifier.checks import DeterministicFloor

# Task-metadata key carrying the ground-truth defect signal for the scripted judge.
# True  -> the output is (injected) defective -> the judge should vote FAIL.
# False -> the output satisfies the goal       -> the judge should vote PASS.
# Absent -> judge abstains for every ballot     -> undecidable (escalate).
META_INJECTED_DEFECT = "c31_injected_defect"
# Optional: number of synthetic ballots and how many dissent, to exercise vote margins
# and ties deterministically.
META_VOTES_TOTAL = "c31_votes_total"
META_VOTES_DISSENT = "c31_votes_dissent"


class ScriptedVerifier:
    """Offline ``Verifier``: floor pre-gate + a deterministic, injected-signal judge."""

    def __init__(self, *, floor: DeterministicFloor | None = None, n: int = 5):
        if n < 1:
            raise ValueError("n must be >= 1")
        self._floor = floor if floor is not None else DeterministicFloor()
        self._n = n

    @property
    def floor(self) -> DeterministicFloor:
        return self._floor

    def check(self, task: TaskInput, output: TaskOutput) -> VerifierResult:
        floor_results = self._floor.run(task, output)
        floor_passed = all(c.passed for c in floor_results)

        verdict, undecidable = self._judge(task)
        passed = floor_passed and verdict.passed and not undecidable
        return VerifierResult(
            task_id=task.sample_id,
            passed=passed,
            floor=floor_results,
            judgement=verdict,
            undecidable=undecidable,
        )

    def _judge(self, task: TaskInput) -> tuple[Verdict, bool]:
        if META_INJECTED_DEFECT not in task.metadata:
            # No ground-truth signal: abstain on every ballot -> undecidable (escalate).
            verdict = Verdict(
                passed=False,
                confidence=0.0,
                rationale="scripted judge: no injected signal — abstain",
                votes_for=0,
                votes_total=0,
            )
            return verdict, True

        defective = bool(task.metadata[META_INJECTED_DEFECT])
        total = int(task.metadata.get(META_VOTES_TOTAL, self._n) or self._n)
        total = max(1, total)
        dissent = int(task.metadata.get(META_VOTES_DISSENT, 0) or 0)
        dissent = min(max(0, dissent), total)

        # Majority votes the ground-truth direction; `dissent` ballots vote the other way.
        truth_pass = not defective
        agree = total - dissent
        votes_for = agree if truth_pass else dissent

        votes_against = total - votes_for
        undecidable = votes_for * 2 == total  # tie
        if votes_for > votes_against:
            passed = True
        else:
            passed = False
        rationale = (
            "scripted judge: goal satisfied"
            if truth_pass
            else "scripted judge: injected defect — goal not satisfied"
        )
        if undecidable:
            rationale = "scripted judge: tie — undecidable"
        verdict = Verdict(
            passed=passed,
            confidence=(agree / total),
            rationale=rationale,
            votes_for=votes_for,
            votes_total=total,
        )
        return verdict, undecidable
