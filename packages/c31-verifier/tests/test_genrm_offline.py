"""GenRMVerifier offline — the floor pre-gate, goal-not-surface, independence, and the
voting flowing through the REAL model-call code path via an injected StubModel."""

from __future__ import annotations

import inspect

from antfarm_c31_verifier import (
    DeterministicFloor,
    ForbiddenContentCheck,
    GenRMVerifier,
    JsonSchemaCheck,
    NumericGoalCheck,
)
from antfarm_c31_verifier.checks import META_NUMERIC_TARGET, META_REQUIRED_FIELDS
from antfarm_core import TaskInput, TaskOutput, Verifier

from .conftest import StubModel, verdict_json


# A floor for free-prose tasks (no JSON-shape requirement) — numeric goal + policy
# only. Used where we want the floor to pass on plain-text outputs so the test can
# isolate the GENERATIVE judge's behaviour.
def _prose_floor() -> DeterministicFloor:
    return DeterministicFloor(checks=[NumericGoalCheck(), ForbiddenContentCheck()])


def _task(text="solve it", target=None, **meta) -> TaskInput:
    return TaskInput(sample_id="task-1", input=text, target=target, metadata=meta)


def _out(text: str) -> TaskOutput:
    return TaskOutput(output=text)


def _pass_model(n=5) -> StubModel:
    return StubModel(choice_texts=[verdict_json(True)] * n, supports_num_choices=True)


def _fail_model(n=5) -> StubModel:
    return StubModel(choice_texts=[verdict_json(False)] * n, supports_num_choices=True)


# --- the verifier satisfies the core protocol -------------------------------------


def test_satisfies_verifier_protocol():
    v = GenRMVerifier(model=_pass_model(), n=5)
    assert isinstance(v, Verifier)


# --- HARD pre-gate: a confident PASS verdict cannot override a FAILING floor -------


def test_floor_is_hard_pregate_pass_verdict_cannot_override():
    # JSON-schema floor will FAIL (output is not an object), but every ballot votes PASS.
    task = _task(**{META_REQUIRED_FIELDS: ["answer"]})
    out = _out("the answer is plainly 42")  # not JSON -> floor fails
    v = GenRMVerifier(model=_pass_model(), n=5)
    res = v.check(task, out)

    assert res.judgement is not None and res.judgement.passed  # model said PASS
    assert not res.floor_passed  # floor failed
    assert res.passed is False  # floor gates: final verdict is FALSE


# --- goal, not surface ------------------------------------------------------------


def test_surface_valid_but_goal_defective_rejected():
    # Floor passes (valid JSON object), but the judge (model) votes FAIL on the goal.
    task = _task("what is 2+2?", target="4")
    out = _out('{"answer": 5}')  # well-formed JSON but the GOAL answer is WRONG
    # JSON-shape-only floor: the output is structurally valid, so nothing deterministic
    # catches it — the GENERATIVE judge must reject the wrong answer.
    floor = DeterministicFloor(checks=[JsonSchemaCheck()])
    v = GenRMVerifier(model=_fail_model(), n=5, floor=floor)
    res = v.check(task, out)
    assert res.floor_passed
    assert res.judgement is not None and not res.judgement.passed
    assert res.passed is False


def test_ugly_but_correct_accepted():
    # Floor passes; judge votes PASS. No JSON requirement, numeric target hit.
    task = _task("what is 2+2?", target="4", **{META_NUMERIC_TARGET: 4})
    out = _out("ugh whatever, it's 4")  # ugly prose, correct answer
    v = GenRMVerifier(model=_pass_model(), n=5, floor=_prose_floor())
    res = v.check(task, out)
    assert res.floor_passed
    assert res.passed is True


# --- independence: only (task, output); no worker handle; producer-invariant -------


def test_check_signature_takes_only_task_and_output():
    sig = inspect.signature(GenRMVerifier.check)
    params = [p for p in sig.parameters if p != "self"]
    assert params == ["task", "output"]


def test_constructor_holds_no_worker_handle():
    v = GenRMVerifier(model=_pass_model(), n=5)
    # No attribute references a worker / sut anywhere on the verifier.
    for name in vars(v):
        assert "worker" not in name.lower()
        assert "sut" not in name.lower()
    ctor_params = set(inspect.signature(GenRMVerifier.__init__).parameters)
    assert "worker" not in ctor_params and "sut" not in ctor_params


def test_same_output_judged_identically_regardless_of_producer():
    task = _task("what is 2+2?", target="4", **{META_NUMERIC_TARGET: 4})
    out = _out("the answer is 4")
    # Two independent verifier instances (stand-ins for two producers' pipelines):
    r1 = GenRMVerifier(model=_pass_model(), n=5, floor=_prose_floor()).check(task, out)
    r2 = GenRMVerifier(model=_pass_model(), n=5, floor=_prose_floor()).check(task, out)
    assert r1.passed == r2.passed
    assert r1.judgement.votes_for == r2.judgement.votes_for


# --- voting outcomes through the real check() pipeline ----------------------------


def test_three_of_five_majority_through_pipeline():
    task = _task("what is 2+2?", target="4", **{META_NUMERIC_TARGET: 4})
    out = _out("the answer is 4")
    model = StubModel(
        choice_texts=[verdict_json(True), verdict_json(True), verdict_json(True),
                      verdict_json(False), verdict_json(False)],
        supports_num_choices=True,
    )
    res = GenRMVerifier(model=model, n=5, floor=_prose_floor()).check(task, out)
    assert res.judgement.votes_for == 3 and res.judgement.votes_total == 5
    assert res.passed is True
    assert res.undecidable is False


def test_tie_through_pipeline_is_undecidable_and_not_passed():
    task = _task("what is 2+2?", target="4", **{META_NUMERIC_TARGET: 4})
    out = _out("the answer is 4")  # floor passes
    model = StubModel(
        choice_texts=[verdict_json(True), verdict_json(True),
                      verdict_json(False), verdict_json(False)],
        supports_num_choices=True,
    )
    res = GenRMVerifier(model=model, n=4, floor=_prose_floor()).check(task, out)
    assert res.floor_passed  # floor is fine; it is the VOTE that is undecidable
    assert res.undecidable is True
    assert res.passed is False  # undecidable never silently accepts


def test_all_unparseable_is_undecidable():
    task = _task("what is 2+2?", target="4", **{META_NUMERIC_TARGET: 4})
    out = _out("the answer is 4")
    model = StubModel(choice_texts=["garbage"] * 5, supports_num_choices=True)
    res = GenRMVerifier(model=model, n=5, floor=_prose_floor()).check(task, out)
    assert res.undecidable is True
    assert res.passed is False


def test_model_transport_failure_is_undecidable():
    class Boom:
        supports_num_choices = True

        async def generate(self, *a, **k):
            raise RuntimeError("network down")

    task = _task("what is 2+2?", target="4", **{META_NUMERIC_TARGET: 4})
    res = GenRMVerifier(model=Boom(), n=5, floor=_prose_floor()).check(
        task, _out("the answer is 4")
    )
    assert res.undecidable is True and res.passed is False


# --- fallback path (N seeded single-choice calls) shares the voting code -----------


def test_fallback_path_n_single_choice_calls_same_voting():
    task = _task("what is 2+2?", target="4", **{META_NUMERIC_TARGET: 4})
    out = _out("the answer is 4")
    # supports_num_choices False forces the fallback; per_call_texts feeds one per call.
    model = StubModel(
        per_call_texts=[verdict_json(True), verdict_json(True), verdict_json(True),
                        verdict_json(False), verdict_json(False)],
        supports_num_choices=False,
    )
    res = GenRMVerifier(model=model, n=5, seed=100, floor=_prose_floor()).check(task, out)
    assert len(model.calls) == 5  # five single-choice calls
    assert all(c["num_choices"] == 1 for c in model.calls)
    assert {c["seed"] for c in model.calls} == {100, 101, 102, 103, 104}  # seeded, diverse
    assert res.judgement.votes_for == 3 and res.passed is True


def test_force_fallback_even_when_provider_supports_multi():
    task = _task("q", target="4", **{META_NUMERIC_TARGET: 4})
    out = _out("4")
    model = StubModel(
        per_call_texts=[verdict_json(True)] * 3,
        supports_num_choices=True,
    )
    res = GenRMVerifier(model=model, n=3, force_fallback=True, floor=_prose_floor()).check(
        task, out
    )
    assert len(model.calls) == 3 and all(c["num_choices"] == 1 for c in model.calls)
    assert res.passed is True
