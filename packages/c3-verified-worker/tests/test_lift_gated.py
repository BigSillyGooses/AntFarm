"""Gated reliability-LIFT test: the REAL GenRMVerifier (claude-haiku-4-5) measuring the
lift over the same A/B. Skipped without ``ANTHROPIC_API_KEY``.

This is the paid, networked counterpart of the always-green offline gate: it proves the
genuine generative verifier — not a scripted stand-in — STRICTLY raises pass^k by detecting
the attempt-1 defect and triggering the worker's retry. The deterministic floor still runs
underneath the model judgement, so the lift is at least as strong as the floor-only case.
"""

from __future__ import annotations

import os

import pytest
from antfarm_c3_verified_worker import AttemptCountWorker, corpus_tasks, measure_lift
from antfarm_c31_verifier import GenRMVerifier
from antfarm_core import load_registry

pytestmark = pytest.mark.integration

K = 2


@pytest.mark.skipif(
    not os.environ.get("ANTHROPIC_API_KEY"),
    reason="gated tier: ANTHROPIC_API_KEY absent",
)
def test_real_genrm_verifier_lifts_pass_hat_k():
    tasks = corpus_tasks()
    verifier = GenRMVerifier(n=3, seed=7)  # default model: anthropic/claude-haiku-4-5

    result = measure_lift(lambda: AttemptCountWorker(), verifier, tasks, K)

    bar = load_registry().hard_metric("reliability_lift").viable_bar
    assert result.reliability_lift >= bar
    assert result.pass_hat_k_verified > result.pass_hat_k_bare
    # Verifier-layer cut: the real verifier rejects surface-valid-but-wrong outputs.
    assert result.verified_metrics.silent_failure_rate < result.bare_silent_failure_rate
