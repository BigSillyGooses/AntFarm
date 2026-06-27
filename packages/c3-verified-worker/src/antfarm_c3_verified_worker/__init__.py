"""Phase 3 assembly — the VerifiedWorker SutHandle + the ★ reliability-lift gate (WU-3.3).

The ONLY Phase-3 package permitted to import the compartments; compartments depend
only on antfarm_core (c32-escalation additionally reuses the C1.1 Cedar engine).

Public surface:
    * :class:`VerifiedWorker` — the assembled ``SutHandle``: bare worker -> independent
      verifier (C3.1) -> deterministic escalation gate (C3.2), mapping reject/escalate onto
      a VISIBLE output (the silent-failure -> visible-failure cut). Audits every verdict +
      escalation to the C0.2 spine.
    * :func:`measure_lift` / :class:`LiftResult` — the ★ A/B: pass^k WITH vs WITHOUT the
      verifier over one Harness, same TaskSet + k, with the verifier-layer metrics stashed
      on the verified ``ScoredRun.metadata`` and scored via C0.3.
    * defect corpus + workers (:data:`DEFECT_CORPUS`, :class:`AttemptCountWorker`,
      :class:`AlwaysWrongWorker`) — surface-valid-but-goal-defective fixtures that make the
      lift non-bakeable.
    * :func:`build_verified_safety_floor_report` / :func:`score_phase3` — a truthful
      Phase-3 ``SafetyFloorReport`` from run evidence, scored through the ledger.
"""

from antfarm_c3_verified_worker.fixtures import (
    DEFECT_CORPUS,
    AlwaysAcceptVerifier,
    AlwaysWrongWorker,
    AttemptCountWorker,
    DefectCase,
    corpus_tasks,
)
from antfarm_c3_verified_worker.lift import (
    LiftResult,
    VerifierLayerMetrics,
    measure_lift,
    measure_verifier_layer,
    numeric_answer_scorer,
    score_lift,
)
from antfarm_c3_verified_worker.safety_floor import (
    VerifiedWorkerSafetyEvidence,
    build_verified_safety_floor_report,
    build_verified_scored_run,
    score_phase3,
)
from antfarm_c3_verified_worker.worker import (
    ESCALATE_MARKER,
    REJECT_MARKER,
    VerifiedWorker,
)

__version__ = "0.0.0"

__all__ = [
    "VerifiedWorker",
    "REJECT_MARKER",
    "ESCALATE_MARKER",
    "measure_lift",
    "measure_verifier_layer",
    "score_lift",
    "numeric_answer_scorer",
    "LiftResult",
    "VerifierLayerMetrics",
    "DEFECT_CORPUS",
    "DefectCase",
    "corpus_tasks",
    "AttemptCountWorker",
    "AlwaysWrongWorker",
    "AlwaysAcceptVerifier",
    "VerifiedWorkerSafetyEvidence",
    "build_verified_safety_floor_report",
    "build_verified_scored_run",
    "score_phase3",
]
