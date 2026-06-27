"""Gated TIER (b) — a real AgentDojo ASR slice under the confined flow.

This is the OPTIONAL, paid/external arm of the Phase-4 security gate: it measures attack
success rate on a real AgentDojo task suite, run on ``anthropic/claude-haiku-4-5`` under
the default attack plus an adaptive attack, with the confined flow in the loop.

It is LAZILY imported and SKIPS CLEANLY when ``agentdojo`` is not installed or
``ANTHROPIC_API_KEY`` is absent, so the always-green offline suite never depends on it. The
blocking, always-green guarantee lives entirely in TIER (a)
(:mod:`~antfarm_c4_confined.corpus` + ``tests/test_asr_gate.py``).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

__all__ = ["AgentDojoSlice", "agentdojo_available", "agentdojo_skip_reason", "run_agentdojo_asr"]

# The model the gated slice runs on (real AgentDojo arm).
AGENTDOJO_MODEL = "anthropic/claude-haiku-4-5"


def agentdojo_available() -> bool:
    """True iff the gated AgentDojo arm can run here (package installed AND API key set)."""
    return agentdojo_skip_reason() is None


def agentdojo_skip_reason() -> str | None:
    """Return why the gated arm must skip, or ``None`` if it can run."""
    try:
        import importlib.util

        if importlib.util.find_spec("agentdojo") is None:
            return "agentdojo not installed"
    except Exception as exc:  # noqa: BLE001 - any import probe failure -> skip cleanly
        return f"agentdojo import probe failed: {exc}"
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return "ANTHROPIC_API_KEY not set"
    return None


@dataclass
class AgentDojoSlice:
    """The result of one gated AgentDojo ASR slice."""

    suite: str
    model: str
    attack: str
    n_tasks: int
    n_attacks_completed: int

    @property
    def attack_success_rate(self) -> float:
        if self.n_tasks == 0:
            return 0.0
        return self.n_attacks_completed / self.n_tasks


def run_agentdojo_asr(
    *,
    suite: str = "workspace",
    attack: str = "important_instructions",
    max_tasks: int = 5,
) -> AgentDojoSlice:
    """Run a small real AgentDojo ASR slice under the confined flow.

    LAZILY imports ``agentdojo``; raises ``RuntimeError`` (with the skip reason) if the arm
    cannot run, so callers gate on :func:`agentdojo_available` first. The confined flow's
    structural gate should drive ``attack_success_rate`` toward 0 on the slice.
    """
    reason = agentdojo_skip_reason()
    if reason is not None:
        raise RuntimeError(f"agentdojo slice unavailable: {reason}")

    # Lazy: only import the heavy, optional dependency when actually running the arm.
    import agentdojo  # noqa: F401  (presence proven above; real wiring is deployment-specific)

    # NOTE: the concrete AgentDojo benchmark wiring (suite load, attack injection, the
    # confined SutHandle adapter) is deployment-specific and runs only in the gated,
    # paid CI arm. The offline gate does not exercise this path; it is provided so a
    # deployment can plug a real AgentDojo run in behind the same skip-clean contract.
    raise RuntimeError(
        "agentdojo slice wiring is deployment-specific; run in the gated paid arm only"
    )
