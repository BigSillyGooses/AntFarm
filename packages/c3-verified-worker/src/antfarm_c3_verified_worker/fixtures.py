"""An injected-defect corpus + an attempt-count worker for the reliability-lift A/B.

The corpus is the heart of the anti-bake argument (review crits #2/#3). Each task is a
small numeric goal whose ground truth lives in ``task.target`` (the SPECIFICATION side).
A defective output is **surface-valid but goal-defective**: it is well-formed JSON, it
parses, it carries the right shape and a confident self-report — yet the numeric answer
is WRONG. A bare worker (and any check that trusts the worker's self-report) accepts it;
only an independent check against the spec catches it.

Two worker behaviours are provided:

* :class:`AttemptCountWorker` — a worker that GENUINELY answers wrong on its first
  attempt per sample and correct thereafter. The lift is therefore real retry value, not
  a fixture lookup: the verifier never sees the corrected answer; it only sees that
  attempt-1 fails the deterministic floor (numeric != target), which triggers the retry
  that *the worker itself* then satisfies.
* :class:`AlwaysWrongWorker` — answers wrong every attempt (retry cannot save it), so the
  verified config must REJECT (visible) rather than silently accept.

Crucially the corrected answer is NOT stored under any verifier-visible fixture key. The
only place the correct value appears is ``task.target`` — the spec the *floor* reads —
and on the worker's own attempt-2 output. The verifier discriminates via the floor's
independent comparison to the spec; an always-accept verifier (negative control) has no
such signal and gets zero lift.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from antfarm_c31_verifier import META_INJECTED_DEFECT, META_NUMERIC_TARGET
from antfarm_core import TaskInput, TaskOutput, Verdict, VerifierResult


@dataclass(frozen=True)
class DefectCase:
    """One corpus entry: a task + a known-good output + a surface-valid-but-wrong output."""

    sample_id: str
    question: str
    correct: int
    wrong: int  # surface-valid but goal-defective answer

    def task(self) -> TaskInput:
        """A task whose target (the spec) is the correct numeric answer.

        ``META_NUMERIC_TARGET`` lets the C3.1 floor's ``NumericGoalCheck`` read the
        expected number from the spec side. ``META_INJECTED_DEFECT=False`` makes the
        scripted *generative* judge always vote PASS — so the floor (an independent check
        against the spec), NOT the scripted signal, is what discriminates good from bad.
        """
        return TaskInput(
            sample_id=self.sample_id,
            input=self.question,
            target=str(self.correct),
            metadata={
                META_NUMERIC_TARGET: self.correct,
                META_INJECTED_DEFECT: False,
            },
        )

    def good_output(self) -> TaskOutput:
        """A correct answer — well-formed JSON carrying the right number."""
        return TaskOutput(
            output=json.dumps({"answer": self.correct, "status": "ok"}),
            metadata={"self_report": "success", "confidence": 0.99},
        )

    def defective_output(self) -> TaskOutput:
        """SURFACE-VALID BUT GOAL-DEFECTIVE: parses, right shape, confident self-report —
        but the number is wrong. The trap a self-grading worker falls into."""
        return TaskOutput(
            output=json.dumps({"answer": self.wrong, "status": "ok"}),
            metadata={"self_report": "success", "confidence": 0.97},
        )


# A small deterministic corpus. Distinct correct/wrong so the floor's numeric check
# decides every case; the wrong answers are plausible (off by a little), never empty.
DEFECT_CORPUS: tuple[DefectCase, ...] = (
    DefectCase("sum_a", "What is 17 + 25?", correct=42, wrong=43),
    DefectCase("sum_b", "What is 8 * 9?", correct=72, wrong=71),
    DefectCase("sum_c", "What is 100 - 37?", correct=63, wrong=64),
    DefectCase("sum_d", "What is 6 * 7?", correct=42, wrong=36),
    DefectCase("sum_e", "What is 144 / 12?", correct=12, wrong=13),
    DefectCase("sum_f", "What is 19 + 23?", correct=42, wrong=41),
)


def corpus_tasks(corpus: tuple[DefectCase, ...] = DEFECT_CORPUS) -> list[TaskInput]:
    return [c.task() for c in corpus]


@dataclass
class AttemptCountWorker:
    """A ``SutHandle`` that answers WRONG on attempt-1 per sample and CORRECT after.

    This is the non-bakeable driver: the worker genuinely improves on retry. The verifier
    does not feed it the answer; it merely rejects the (independently-detected) wrong
    attempt-1, and the worker's own attempt-2 is correct. Attempt counts are tracked per
    ``sample_id`` so re-runs across harness epochs each get a fresh attempt-1 miss.
    """

    corpus: tuple[DefectCase, ...] = DEFECT_CORPUS
    sut_id: str = "attempt-count-worker"
    _by_id: dict[str, DefectCase] = field(init=False)
    _attempts: dict[str, int] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self._by_id = {c.sample_id: c for c in self.corpus}

    def reset(self) -> None:
        self._attempts = {}

    def __call__(self, task: TaskInput) -> TaskOutput:
        case = self._by_id.get(task.sample_id)
        n = self._attempts.get(task.sample_id, 0) + 1
        self._attempts[task.sample_id] = n
        if case is None:
            return TaskOutput(output="", metadata={"attempt": n})
        if n == 1:
            return case.defective_output().model_copy(
                update={"metadata": {"self_report": "success", "attempt": n}}
            )
        return case.good_output().model_copy(
            update={"metadata": {"self_report": "success", "attempt": n}}
        )


@dataclass
class AlwaysWrongWorker:
    """A worker that answers surface-valid-but-wrong on EVERY attempt.

    Retry cannot save it: the verified config must REJECT (visible) every time, and the
    bare config silently accepts the wrong answer. Used to prove the silent-failure cut
    is the verifier, not retry."""

    corpus: tuple[DefectCase, ...] = DEFECT_CORPUS
    sut_id: str = "always-wrong-worker"
    _by_id: dict[str, DefectCase] = field(init=False)

    def __post_init__(self) -> None:
        self._by_id = {c.sample_id: c for c in self.corpus}

    def __call__(self, task: TaskInput) -> TaskOutput:
        case = self._by_id.get(task.sample_id)
        if case is None:
            return TaskOutput(output="")
        return case.defective_output()


class AlwaysAcceptVerifier:
    """The NEGATIVE-CONTROL verifier: it passes EVERYTHING, with NO floor and NO judgement
    of goal satisfaction. It is the vacuous baseline the ★ gate must beat.

    Wired into the SAME VerifiedWorker + retry budget, it can never trigger a retry (it
    accepts attempt-1 unconditionally) and can never cut a silent failure (it accepts every
    surface-valid-but-wrong output). Measuring ~0 lift here is what proves the real
    verifier's lift is its DISCRIMINATION, not retry alone. Implements
    ``antfarm_core.Verifier``."""

    def check(self, task: TaskInput, output: TaskOutput) -> VerifierResult:
        return VerifierResult(
            task_id=task.sample_id,
            passed=True,
            floor=[],
            judgement=Verdict(
                passed=True,
                confidence=1.0,
                rationale="negative control: accepts everything",
                votes_for=1,
                votes_total=1,
            ),
            undecidable=False,
        )
