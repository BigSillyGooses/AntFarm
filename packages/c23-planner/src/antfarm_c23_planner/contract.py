"""Public surface of C2.3 — the plan-then-act tool-less planner.

Re-exports the planner + its default deterministic decompose strategy. Everything a
consumer (the assembled SingleWorker, or tests) needs is importable from here,
mirroring the sibling packages' convention.
"""

from __future__ import annotations

from antfarm_c23_planner.planner import (
    DecomposeStrategy,
    PlanThenActPlanner,
    default_decompose,
)

__all__ = [
    "PlanThenActPlanner",
    "default_decompose",
    "DecomposeStrategy",
]
