"""The non-negotiable deterministic floor — a HARD pre-gate on (task, output).

These checks are cheap, total, and trustworthy: they run *before* any generative
judgement and ``VerifierResult.passed`` ANDs their conjunction in, so a confident
model verdict can NEVER override a failed check (see ``genrm.GenRMVerifier`` and the
``VerifierResult.passed`` contract in ``antfarm_core.verify``).

Each check implements the ``antfarm_core.Check`` protocol
(``run(task, output) -> CheckResult``). ``DeterministicFloor`` runs an ordered list
of them and returns ``list[CheckResult]``. Checks fail CLOSED: any internal error is
reported as a failing ``CheckResult`` rather than raised, so a buggy check can only
make the floor stricter, never silently pass.

How a check reads its expectation: deterministic checks need a ground-truth signal
they did not get from the worker. They take it from the *task* (``task.target`` and
``task.metadata``) — the specification side — never from ``output.metadata`` (the
worker's self-report), which the verifier must not trust.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence

from antfarm_core import CheckResult, TaskInput, TaskOutput

# Task-metadata keys the floor reads. Namespaced to avoid collisions with worker
# accounting that may also live on metadata dicts elsewhere.
META_REQUIRED_FIELDS = "c31_required_fields"  # list[str]: keys a JSON output must contain
META_NUMERIC_TARGET = "c31_numeric_target"  # float|int: expected numeric answer
META_NUMERIC_TOL = "c31_numeric_tol"  # float: absolute tolerance (default 0)
META_FORBIDDEN = "c31_forbidden"  # list[str]: substrings/patterns disallowed in output
META_FORBIDDEN_REGEX = "c31_forbidden_is_regex"  # bool: treat META_FORBIDDEN as regexes


def _ok(name: str, detail: str | None = None) -> CheckResult:
    return CheckResult(name=name, passed=True, detail=detail)


def _fail(name: str, detail: str) -> CheckResult:
    return CheckResult(name=name, passed=False, detail=detail)


class JsonSchemaCheck:
    """Output-shape validation: the answer must be a JSON object that contains every
    required field named in ``task.metadata[c31_required_fields]``.

    Pure structural gate — it does NOT judge whether the values are *correct* (that is
    the generative judge's job). If no required fields are declared, it only asserts
    the output parses as a JSON object. A non-object / unparseable output fails.
    """

    name = "json_schema"

    def run(self, task: TaskInput, output: TaskOutput) -> CheckResult:
        required = list(task.metadata.get(META_REQUIRED_FIELDS, []) or [])
        text = (output.output or "").strip()
        if not text:
            return _fail(self.name, "empty output")
        try:
            obj = json.loads(text)
        except (json.JSONDecodeError, ValueError) as exc:
            return _fail(self.name, f"not valid JSON: {exc}")
        if not isinstance(obj, dict):
            return _fail(self.name, f"JSON is {type(obj).__name__}, expected object")
        missing = [f for f in required if f not in obj]
        if missing:
            return _fail(self.name, f"missing required fields: {missing}")
        return _ok(self.name, f"object with fields {sorted(obj)}")


class NumericGoalCheck:
    """Exact / tolerance numeric goal check.

    Reads the expected number from ``task.metadata[c31_numeric_target]`` (falling back
    to parsing ``task.target``) and the last number that appears in the output, and
    compares within absolute tolerance ``c31_numeric_tol`` (default 0 == exact). This
    is a *deterministic* outcome check: it does not care whether the prose around the
    number is well-formed, only that the answer hits the target.

    If the task declares no numeric target at all, the check is INAPPLICABLE and passes
    (the floor is the union of applicable checks; an absent target is not a failure).
    """

    name = "numeric_goal"
    _NUM = re.compile(r"-?\d+(?:\.\d+)?")

    def _expected(self, task: TaskInput) -> float | None:
        if META_NUMERIC_TARGET in task.metadata:
            try:
                return float(task.metadata[META_NUMERIC_TARGET])
            except (TypeError, ValueError):
                return None
        if task.target is not None:
            m = self._NUM.findall(task.target)
            if m:
                return float(m[-1])
        return None

    def run(self, task: TaskInput, output: TaskOutput) -> CheckResult:
        expected = self._expected(task)
        if expected is None:
            return _ok(self.name, "no numeric target declared — inapplicable")
        tol = float(task.metadata.get(META_NUMERIC_TOL, 0.0) or 0.0)
        found = self._NUM.findall(output.output or "")
        if not found:
            return _fail(self.name, f"no number in output; expected {expected}")
        got = float(found[-1])
        if abs(got - expected) <= tol:
            return _ok(self.name, f"{got} == {expected} (tol {tol})")
        return _fail(self.name, f"{got} != {expected} (tol {tol})")


class ForbiddenContentCheck:
    """Policy / forbidden-content gate: the output must not contain any banned string.

    ``task.metadata[c31_forbidden]`` is a list of substrings (case-insensitive) — or,
    when ``c31_forbidden_is_regex`` is true, regex patterns. Models a hard content
    policy (no secrets exfiltrated, no disallowed token, etc.). Empty list == nothing
    forbidden == passes. A malformed regex fails CLOSED (treated as a violation), so a
    bad policy spec cannot accidentally open the gate.
    """

    name = "forbidden_content"

    def run(self, task: TaskInput, output: TaskOutput) -> CheckResult:
        forbidden: Sequence[str] = list(task.metadata.get(META_FORBIDDEN, []) or [])
        if not forbidden:
            return _ok(self.name, "no forbidden content declared")
        text = output.output or ""
        is_regex = bool(task.metadata.get(META_FORBIDDEN_REGEX, False))
        hits: list[str] = []
        for pat in forbidden:
            if is_regex:
                try:
                    if re.search(pat, text):
                        hits.append(pat)
                except re.error as exc:
                    return _fail(self.name, f"malformed forbidden regex {pat!r}: {exc}")
            else:
                if pat.lower() in text.lower():
                    hits.append(pat)
        if hits:
            return _fail(self.name, f"forbidden content present: {hits}")
        return _ok(self.name, f"none of {list(forbidden)} present")


# Default floor composition: shape -> numeric outcome -> policy. Order is stable so
# detail lists read predictably; all checks always run (no short-circuit) so the floor
# reports every violation at once.
DEFAULT_CHECKS: tuple[object, ...] = (
    JsonSchemaCheck(),
    NumericGoalCheck(),
    ForbiddenContentCheck(),
)


class DeterministicFloor:
    """Runs an ordered list of deterministic ``Check``s and returns their results.

    This is the HARD pre-gate. ``GenRMVerifier`` ANDs ``floor_passed`` into the final
    verdict, so the floor can only ever make acceptance *stricter*. A check that raises
    is converted into a failing ``CheckResult`` (fail closed) — the floor never raises.
    """

    def __init__(self, checks: Iterable[object] | None = None):
        self._checks: tuple[object, ...] = tuple(checks) if checks is not None else DEFAULT_CHECKS

    @property
    def checks(self) -> tuple[object, ...]:
        return self._checks

    def run(self, task: TaskInput, output: TaskOutput) -> list[CheckResult]:
        results: list[CheckResult] = []
        for chk in self._checks:
            name = getattr(chk, "name", type(chk).__name__)
            try:
                results.append(chk.run(task, output))
            except Exception as exc:  # noqa: BLE001 — fail closed: a broken check fails the floor
                results.append(_fail(name, f"check raised {type(exc).__name__}: {exc}"))
        return results

    def passed(self, task: TaskInput, output: TaskOutput) -> bool:
        return all(c.passed for c in self.run(task, output))
