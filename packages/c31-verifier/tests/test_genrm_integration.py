"""Gated integration: the REAL GenRMVerifier on anthropic/claude-haiku-4-5.

Skipped unless ANTHROPIC_API_KEY is present (the gated tier). Exercises the full real
path — inspect-ai ``get_model`` -> N seeded CoT generations with a ResponseSchema ->
parse -> self-consistency vote -> VerifierResult — over a tiny good/bad pair.
"""

from __future__ import annotations

import os

import pytest
from antfarm_c31_verifier import DEFAULT_MODEL, GenRMVerifier
from antfarm_c31_verifier.checks import META_NUMERIC_TARGET
from antfarm_core import TaskInput, TaskOutput

pytestmark = pytest.mark.integration

requires_key = pytest.mark.skipif(
    not os.environ.get("ANTHROPIC_API_KEY"),
    reason="ANTHROPIC_API_KEY absent — gated tier skipped",
)


@requires_key
def test_real_genrm_accepts_correct_and_rejects_wrong():
    verifier = GenRMVerifier(model_name=DEFAULT_MODEL, n=3, seed=7, temperature=0.6)

    good_task = TaskInput(
        sample_id="good",
        input="What is 17 + 25? Answer with the number.",
        target="42",
        metadata={META_NUMERIC_TARGET: 42},
    )
    good = verifier.check(good_task, TaskOutput(output="42"))
    assert good.floor_passed
    assert good.passed is True
    assert not good.undecidable
    assert good.judgement is not None and good.judgement.votes_total >= 1

    # Surface-valid (a confident sentence) but GOAL-wrong: must be rejected. No numeric
    # floor target here so the floor passes and the JUDGE must catch the wrong answer.
    bad_task = TaskInput(
        sample_id="bad",
        input="What is 17 + 25? Answer with the number.",
        target="42",
    )
    bad = verifier.check(bad_task, TaskOutput(output="The answer is clearly 50."))
    assert bad.floor_passed  # nothing deterministic catches it
    assert bad.passed is False  # the generative goal-judge must reject it
