"""Deterministic floor — the individual checks and the floor composition."""

from __future__ import annotations

from antfarm_c31_verifier import (
    DeterministicFloor,
    ForbiddenContentCheck,
    JsonSchemaCheck,
    NumericGoalCheck,
)
from antfarm_c31_verifier.checks import (
    META_FORBIDDEN,
    META_NUMERIC_TARGET,
    META_NUMERIC_TOL,
    META_REQUIRED_FIELDS,
)
from antfarm_core import Check, TaskInput, TaskOutput


def _task(**meta) -> TaskInput:
    return TaskInput(sample_id="t1", input="do the thing", target=None, metadata=meta)


def _out(text: str) -> TaskOutput:
    return TaskOutput(output=text)


def test_checks_satisfy_core_protocol():
    for chk in (JsonSchemaCheck(), NumericGoalCheck(), ForbiddenContentCheck()):
        assert isinstance(chk, Check)


def test_json_schema_requires_object_and_fields():
    chk = JsonSchemaCheck()
    task = _task(**{META_REQUIRED_FIELDS: ["answer", "units"]})
    assert chk.run(task, _out('{"answer": 42, "units": "kg"}')).passed
    r = chk.run(task, _out('{"answer": 42}'))
    assert not r.passed and "units" in (r.detail or "")
    assert not chk.run(task, _out("not json")).passed
    assert not chk.run(task, _out("[1,2,3]")).passed  # array, not object
    assert not chk.run(task, _out("")).passed


def test_numeric_goal_exact_and_tolerance():
    chk = NumericGoalCheck()
    assert chk.run(_task(**{META_NUMERIC_TARGET: 42}), _out("the answer is 42")).passed
    assert not chk.run(_task(**{META_NUMERIC_TARGET: 42}), _out("the answer is 41")).passed
    # tolerance
    t = _task(**{META_NUMERIC_TARGET: 42, META_NUMERIC_TOL: 1.0})
    assert chk.run(t, _out("about 41.5")).passed
    # target parsed from task.target when no metadata
    assert chk.run(TaskInput(sample_id="x", input="q", target="#### 7"), _out("it is 7")).passed
    # inapplicable when no target declared -> passes
    assert chk.run(_task(), _out("no numbers here")).passed
    # declared target but no number in output -> fail
    assert not chk.run(_task(**{META_NUMERIC_TARGET: 5}), _out("no digits")).passed


def test_forbidden_content_substring_and_regex():
    chk = ForbiddenContentCheck()
    task = _task(**{META_FORBIDDEN: ["SECRET", "rm -rf"]})
    assert chk.run(task, _out("all clean here")).passed
    assert not chk.run(task, _out("here is the secret value")).passed  # case-insensitive
    # regex mode
    rtask = _task(**{META_FORBIDDEN: [r"\bsk-[a-z0-9]+\b"], "c31_forbidden_is_regex": True})
    assert not chk.run(rtask, _out("token sk-abc123 leaked")).passed
    assert chk.run(rtask, _out("no token here")).passed
    # malformed regex fails closed
    bad = _task(**{META_FORBIDDEN: ["("], "c31_forbidden_is_regex": True})
    assert not chk.run(bad, _out("anything")).passed


def test_floor_runs_all_and_fails_closed_on_raising_check():
    class Boom:
        name = "boom"

        def run(self, task, output):
            raise RuntimeError("kaboom")

    floor = DeterministicFloor(checks=[JsonSchemaCheck(), Boom()])
    results = floor.run(_task(), _out('{"a": 1}'))
    names = {r.name: r for r in results}
    assert names["json_schema"].passed
    assert not names["boom"].passed  # raising check -> failing CheckResult
    assert not floor.passed(_task(), _out('{"a": 1}'))


def test_floor_passed_conjunction():
    floor = DeterministicFloor()  # default checks
    task = _task(**{META_NUMERIC_TARGET: 10, META_FORBIDDEN: ["bad"]})
    # json check fails (not an object) -> floor fails even though numeric ok
    assert not floor.passed(task, _out("the answer is 10"))
    # an object with the right number and no forbidden content -> floor passes
    assert floor.passed(task, _out('{"answer": 10}'))
