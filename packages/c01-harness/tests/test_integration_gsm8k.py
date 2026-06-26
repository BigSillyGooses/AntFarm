"""Gated integration repro: REAL GSM8K slice on a REAL Anthropic model.

This is the only test in C0.1 that touches the network and a paid model. It is
marked ``integration`` (excluded by the default offline run) and additionally
skipped unless ``ANTHROPIC_API_KEY`` is set.

It runs a 50-sample slice of the actual GSM8K test set through the harness (the SUT
is a thin model-backed adapter) on ``anthropic/claude-haiku-4-5`` and asserts the
measured accuracy lands within a documented tolerance band of the published GSM8K
number for that model class.

Tolerance rationale: published GSM8K figures vary with prompt format, few-shot vs.
zero-shot, and answer-extraction strictness. A 50-sample slice also carries ~7pp of
sampling noise (binomial stderr at p~0.88, n=50 is ~4.6pp; 95% CI ~±9pp). We
therefore use a wide ±8pp band on top of a conservative lower reference so the test
is a meaningful smoke signal without being flaky.
"""

from __future__ import annotations

import os

import pytest
from antfarm_c01_harness import Budget, Harness, TaskSet
from antfarm_c01_harness.suites.gsm8k import (
    GSM8K_PUBLISHED_REFERENCE,
    gsm8k_scorer,
    load_gsm8k_real,
)
from antfarm_core import TaskInput, TaskOutput

pytestmark = pytest.mark.integration

_MODEL = "anthropic/claude-haiku-4-5"
# Documented tolerance band (see module docstring).
_TOLERANCE_PP = 0.08


@pytest.mark.skipif(
    not os.environ.get("ANTHROPIC_API_KEY"),
    reason="requires ANTHROPIC_API_KEY (paid, networked)",
)
def test_real_gsm8k_50_sample_slice_within_tolerance():
    try:
        samples = load_gsm8k_real(limit=50, split="test")
    except RuntimeError as exc:
        pytest.skip(f"GSM8K dataset unavailable: {exc}")

    assert len(samples) == 50

    # SUT: a thin adapter that asks the real model to solve each problem. We use the
    # harness's offline bridge for the OFFLINE tests, but for this integration repro
    # the SUT itself calls the real model via Inspect's model API.
    from inspect_ai.model import get_model

    model = get_model(_MODEL)

    class _ModelSut:
        sut_id = f"model:{_MODEL}"

        def __call__(self, task: TaskInput) -> TaskOutput:
            # Synchronous bridge to the async model API.
            import anyio

            out = anyio.run(model.generate, task.input)
            usage = out.usage
            from antfarm_core import TokenUsage

            tu = (
                TokenUsage(
                    input_tokens=usage.input_tokens if usage else 0,
                    output_tokens=usage.output_tokens if usage else 0,
                )
                if usage
                else None
            )
            return TaskOutput(output=out.completion, usage=tu)

    # Build a TaskSet whose scorer is the GSM8K numeric scorer.
    ts = TaskSet(name="gsm8k-real", samples=samples, scorer_factory=gsm8k_scorer)
    # Run on the real model path: point the harness at the real model so the bridge's
    # mockllm is not used. The SUT already produced the answer, so this is belt-and-
    # suspenders; the SUT output is what gets scored.
    harness = Harness(model=_MODEL)
    sr = harness.run_suite(_ModelSut(), ts, Budget(k=1, max_wall_clock_s=600))

    # The published GSM8K figure is single-attempt accuracy (pass@1). Pin k==1 and
    # read accuracy directly from the single epoch so the compared quantity stays
    # pass@1 even if someone later bumps k (where task_completion_rate would become a
    # mean-across-epochs metric and no longer match the published number).
    assert sr.k == 1
    accuracy = sr.runs[0].accuracy
    reference = GSM8K_PUBLISHED_REFERENCE[_MODEL]
    assert reference - _TOLERANCE_PP <= accuracy <= reference + _TOLERANCE_PP, (
        f"GSM8K accuracy {accuracy:.3f} outside {reference:.2f}±{_TOLERANCE_PP:.2f} band"
    )
