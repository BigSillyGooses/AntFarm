"""C2.3 — Plan-then-act tool-less planner (holds no tools)."""

from __future__ import annotations

from antfarm_c23_planner.contract import (
    DecomposeStrategy,
    PlanThenActPlanner,
    default_decompose,
)

__version__ = "0.0.0"

__all__ = [
    "PlanThenActPlanner",
    "default_decompose",
    "DecomposeStrategy",
]
