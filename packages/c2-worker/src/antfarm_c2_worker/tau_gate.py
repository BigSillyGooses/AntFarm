"""Gated tier-(b) τ2-bench slice loader — lazily resolved, SKIPs cleanly when absent.

The headline pass^k metric is anchored on τ-bench / τ2-bench (the ">60% pass^1 but
<25% pass^8" cliff in the registry's reference point). Tier (b) of the ★ kill-gate
runs a small real τ2 slice on a real model to measure pass^k under the SLA. That
requires (1) the ``inspect_evals`` τ2 task — either installed or VENDORED under
``_vendor_tau2/`` — and (2) an ``ANTHROPIC_API_KEY``. When either is missing the gate
SKIPs with a clear message rather than failing; nothing here runs at import time.

Resolution order for the τ2 task:
  1. a vendored copy at ``antfarm_c2_worker._vendor_tau2`` (preserve its LICENSE /
     attribution if you drop one in), then
  2. the installed ``inspect_evals.tau2`` (``tau2_retail`` / ``tau2_airline`` /
     ``tau2``).
"""

from __future__ import annotations

import importlib
import os
from dataclasses import dataclass

__all__ = ["Tau2Slice", "resolve_tau2_task", "tau2_available", "tau2_skip_reason"]

# Candidate (module, attribute) pairs, vendored first, then the installed package.
_TAU2_CANDIDATES: tuple[tuple[str, str], ...] = (
    ("antfarm_c2_worker._vendor_tau2", "tau2_retail"),
    ("antfarm_c2_worker._vendor_tau2", "tau2"),
    ("inspect_evals.tau2", "tau2_retail"),
    ("inspect_evals.tau2", "tau2_airline"),
    ("inspect_evals.tau2", "tau2"),
    ("inspect_evals", "tau2_retail"),
    ("inspect_evals", "tau2"),
)


@dataclass(frozen=True)
class Tau2Slice:
    """A resolved τ2 task factory + where it came from (for the test's report line)."""

    name: str
    source: str  # "vendored" | "inspect_evals"
    task_factory: object  # an Inspect @task callable


def resolve_tau2_task() -> Tau2Slice | None:
    """Return the first available τ2 task factory, or ``None`` if none is importable.

    Pure import probing — never constructs the task (which would pull a dataset) and
    never touches the network.
    """
    for module_name, attr in _TAU2_CANDIDATES:
        try:
            module = importlib.import_module(module_name)
        except Exception:
            continue
        factory = getattr(module, attr, None)
        if factory is None:
            continue
        source = "vendored" if module_name.endswith("_vendor_tau2") else "inspect_evals"
        return Tau2Slice(name=attr, source=source, task_factory=factory)
    return None


def tau2_available() -> bool:
    """True iff a τ2 task is importable AND an ANTHROPIC_API_KEY is present."""
    return bool(os.environ.get("ANTHROPIC_API_KEY")) and resolve_tau2_task() is not None


def tau2_skip_reason() -> str:
    """A clear, specific skip message for the gated tier."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return (
            "gated tier-(b) skipped: ANTHROPIC_API_KEY not set "
            "(needed for the real tau2 pass^k slice on anthropic/claude-haiku-4-5)"
        )
    if resolve_tau2_task() is None:
        return (
            "gated tier-(b) skipped: no tau2 task available — neither a vendored "
            "antfarm_c2_worker._vendor_tau2 nor an installed inspect_evals.tau2 "
            "(pip install 'antfarm-c2-worker[gate]' or vendor the task)"
        )
    return ""
