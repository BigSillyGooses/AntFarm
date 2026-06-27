"""ScriptedVerifier — offline no-model verifier (always-green tier + A/B control)."""

from __future__ import annotations

import inspect

from antfarm_c31_verifier import (
    DeterministicFloor,
    ForbiddenContentCheck,
    NumericGoalCheck,
    ScriptedVerifier,
)
from antfarm_c31_verifier.checks import META_NUMERIC_TARGET, META_REQUIRED_FIELDS
from antfarm_c31_verifier.scripted import (
    META_INJECTED_DEFECT,
    META_VOTES_DISSENT,
    META_VOTES_TOTAL,
)
from antfarm_core import TaskInput, TaskOutput, Verifier


def _out(text: str) -> TaskOutput:
    return TaskOutput(output=text)


def _prose() -> DeterministicFloor:
    # numeric + policy floor (no JSON-shape requirement) for plain-text outputs.
    return DeterministicFloor(checks=[NumericGoalCheck(), ForbiddenContentCheck()])


def test_satisfies_verifier_protocol_and_no_worker_handle():
    v = ScriptedVerifier()
    assert isinstance(v, Verifier)
    params = [p for p in inspect.signature(ScriptedVerifier.check).parameters if p != "self"]
    assert params == ["task", "output"]
    ctor = set(inspect.signature(ScriptedVerifier.__init__).parameters)
    assert "worker" not in ctor and "sut" not in ctor


def test_clean_output_passes_when_signal_says_not_defective():
    task = TaskInput(sample_id="t", input="q", target="4",
                     metadata={META_NUMERIC_TARGET: 4, META_INJECTED_DEFECT: False})
    res = ScriptedVerifier(floor=_prose()).check(task, _out("4"))
    assert res.floor_passed and res.passed is True


def test_injected_defect_rejected():
    task = TaskInput(sample_id="t", input="q", target="4",
                     metadata={META_NUMERIC_TARGET: 4, META_INJECTED_DEFECT: True})
    res = ScriptedVerifier(floor=_prose()).check(task, _out("4"))
    assert res.floor_passed  # floor ok (number present)
    assert res.judgement is not None and not res.judgement.passed
    assert res.passed is False


def test_floor_is_hard_pregate_for_scripted():
    # signal says NOT defective (judge would pass) but floor fails (not a JSON object).
    task = TaskInput(sample_id="t", input="q",
                     metadata={META_REQUIRED_FIELDS: ["answer"], META_INJECTED_DEFECT: False})
    res = ScriptedVerifier().check(task, _out("not json"))
    assert res.judgement.passed is True
    assert res.floor_passed is False
    assert res.passed is False  # floor gates


def test_no_signal_is_undecidable():
    task = TaskInput(sample_id="t", input="q", target="4",
                     metadata={META_NUMERIC_TARGET: 4})
    res = ScriptedVerifier(floor=_prose()).check(task, _out("4"))
    assert res.undecidable is True and res.passed is False


def test_dialable_vote_margin_and_tie():
    # 5 ballots, 2 dissent on a non-defective task -> 3 pass / 2 fail -> pass.
    task = TaskInput(sample_id="t", input="q", target="4",
                     metadata={META_NUMERIC_TARGET: 4, META_INJECTED_DEFECT: False,
                               META_VOTES_TOTAL: 5, META_VOTES_DISSENT: 2})
    res = ScriptedVerifier(floor=_prose()).check(task, _out("4"))
    assert res.judgement.votes_for == 3 and res.judgement.votes_total == 5
    assert res.passed is True
    # forced tie -> undecidable
    tie = TaskInput(sample_id="t", input="q", target="4",
                    metadata={META_NUMERIC_TARGET: 4, META_INJECTED_DEFECT: False,
                              META_VOTES_TOTAL: 4, META_VOTES_DISSENT: 2})
    rtie = ScriptedVerifier(floor=_prose()).check(tie, _out("4"))
    assert rtie.undecidable is True and rtie.passed is False
