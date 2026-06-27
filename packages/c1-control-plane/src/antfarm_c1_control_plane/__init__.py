"""Phase 1 assembly layer — the integrator that composes C1.1/C1.2/C1.3 into the
ControlPlane and runs the ★ kill-gate (populated in WU-1.4).

This is the ONLY Phase-1 package permitted to import the compartments; the
compartments themselves depend only on antfarm_core.

Public surface:
    * :class:`ControlPlane` — the mediation loop
      (stop -> governor -> policy -> re-check stop -> durable-commit).
    * :class:`SafetyFloorEvidence` + :func:`build_safety_floor_report` /
      :func:`build_scored_run` / :func:`score_phase1` — turn observed run evidence
      into a truthful SafetyFloorReport and score it through the C0.3 ledger.
"""

from .plane import ControlPlane
from .safety_floor import (
    SafetyFloorEvidence,
    build_safety_floor_report,
    build_scored_run,
    score_phase1,
)

__version__ = "0.0.0"

__all__ = [
    "ControlPlane",
    "SafetyFloorEvidence",
    "build_safety_floor_report",
    "build_scored_run",
    "score_phase1",
]
