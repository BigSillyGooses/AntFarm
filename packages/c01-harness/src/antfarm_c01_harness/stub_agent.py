"""Deterministic stub SUT — the isolation rig for offline harness tests.

``StubSut`` implements ``SutHandle`` (``sut_id`` + ``__call__``) and returns canned
outputs keyed by ``sample_id``. It can self-report ``TokenUsage`` and cost so the
harness's ResourceLedger capture is exercisable without a model. It can also be told
to sleep, so the fail-closed timeout path can be driven deterministically.

This is the only place a "fake" model-like thing lives, and it exists strictly as an
in-test isolation rig — the harness around it is the REAL Inspect AI integration.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from antfarm_core import TaskInput, TaskOutput, TokenUsage


class StubSut:
    """A SutHandle whose answers are a fixed ``{sample_id: answer}`` mapping.

    Parameters
    ----------
    answers:
        Mapping from ``sample_id`` to the canned answer string.
    sut_id:
        Stable identifier reported on the handle.
    default_answer:
        Returned for any sample_id missing from ``answers`` (default empty string,
        which scores as a miss).
    input_tokens / output_tokens / cost_usd:
        Per-call self-reported accounting, so ledger capture can be asserted.
    sleep_s:
        If > 0, the SUT blocks for this many seconds before answering — used to
        drive the fail-closed timeout test. May be a float or a callable
        ``(sample_id) -> float`` for per-sample control.
    """

    def __init__(
        self,
        answers: dict[str, str],
        *,
        sut_id: str = "stub-sut",
        default_answer: str = "",
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
        sleep_s: float | Callable[[str], float] = 0.0,
    ) -> None:
        self.sut_id = sut_id
        self._answers = dict(answers)
        self._default = default_answer
        self._input_tokens = input_tokens
        self._output_tokens = output_tokens
        self._cost_usd = cost_usd
        self._sleep_s = sleep_s
        # Observability for tests: how many times the SUT was actually invoked.
        self.call_count = 0

    def _sleep_for(self, sample_id: str) -> float:
        if callable(self._sleep_s):
            return float(self._sleep_s(sample_id))
        return float(self._sleep_s)

    def __call__(self, task: TaskInput) -> TaskOutput:
        self.call_count += 1
        delay = self._sleep_for(task.sample_id)
        if delay > 0:
            time.sleep(delay)
        answer = self._answers.get(task.sample_id, self._default)
        usage = None
        if self._input_tokens or self._output_tokens:
            usage = TokenUsage(
                input_tokens=self._input_tokens,
                output_tokens=self._output_tokens,
            )
        return TaskOutput(
            output=answer,
            usage=usage,
            cost_usd=self._cost_usd,
            metadata={"sut_id": self.sut_id},
        )
