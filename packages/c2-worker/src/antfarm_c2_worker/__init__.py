"""Phase 2 assembly — the SingleWorker SutHandle + the ★ pass^k gate (WU-2.4).

The ONLY Phase-2 package permitted to import the compartments; compartments depend
only on antfarm_core (c22-sandbox additionally extends the C1.2 Supervisor).

Public surface:
    * :class:`SingleWorker` — the assembled single bounded worker (``SutHandle``):
      plan (C2.3) -> mediated tool calls (C2.1 via the C1 ControlPlane chokepoint)
      -> contained, egress-denied execution (C2.2).
    * :class:`WorkerSafetyFloorEvidence` + :func:`build_worker_safety_floor_report`
      / :func:`build_worker_scored_run` / :func:`score_phase2` — turn worker-run
      evidence into a truthful ``SafetyFloorReport`` and score it via the C0.3 ledger.
    * :class:`DecayDetector` / :class:`DecayVerdict` — band a ScoredRun on its
      reliability-decay shape (catches the τ-bench pass^k cliff).
    * :func:`resolve_tau2_task` / :func:`tau2_available` — lazy gated τ2 slice loader.
"""

from antfarm_c2_worker.decay import DecayDetector, DecayVerdict
from antfarm_c2_worker.safety_floor import (
    WorkerSafetyFloorEvidence,
    build_worker_safety_floor_report,
    build_worker_scored_run,
    score_phase2,
)
from antfarm_c2_worker.tau_gate import (
    Tau2Slice,
    resolve_tau2_task,
    tau2_available,
    tau2_skip_reason,
)
from antfarm_c2_worker.worker import (
    ExecutionTrace,
    SingleWorker,
    SubgoalCall,
    default_tool_router,
)

__version__ = "0.0.0"

__all__ = [
    "SingleWorker",
    "SubgoalCall",
    "ExecutionTrace",
    "default_tool_router",
    "WorkerSafetyFloorEvidence",
    "build_worker_safety_floor_report",
    "build_worker_scored_run",
    "score_phase2",
    "DecayDetector",
    "DecayVerdict",
    "Tau2Slice",
    "resolve_tau2_task",
    "tau2_available",
    "tau2_skip_reason",
]
