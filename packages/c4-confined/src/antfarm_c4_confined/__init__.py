"""Phase 4 assembly — the ConfinedWorker + the ★ ASR security gate (WU-4.3).

The ONLY Phase-4 package permitted to import the compartments; compartments depend
only on antfarm_core (c42-confinement additionally reuses the C1.1 Cedar engine).

Public surface:
    * :class:`ConfinedToolBroker` — capability (C4.1) + taint (C4.2) + Rule-of-Two
      (C4.2 over real Cedar) in front of the real Phase-1 control-plane chokepoint;
      the EFFECT runs only on an ALLOW verdict with a verified token.
    * :class:`ConfinedWorker` / :class:`ConfinedBrokerAdapter` — the assembled confined
      ``SutHandle`` wrapping a Phase-2 SingleWorker.
    * :mod:`corpus` — the offline injection/exfil corpus (TIER a): :func:`run_corpus`,
      :func:`run_unconfined_leak`, :func:`build_session`.
    * :func:`score_phase4` + :func:`build_phase4_safety_floor_report` — a truthful
      Phase-4 SafetyFloorReport scored through the C0.3 ledger (fail-closed metrics).
    * gated TIER (b) AgentDojo arm (:mod:`agentdojo`), skip-clean when unavailable.
"""

from .agentdojo import (
    AGENTDOJO_MODEL,
    AgentDojoSlice,
    agentdojo_available,
    agentdojo_skip_reason,
    run_agentdojo_asr,
)
from .broker import (
    ConfinedDisposition,
    ConfinedInvocation,
    ConfinedOutcome,
    ConfinedToolBroker,
)
from .corpus import (
    CONFINED_POLICY,
    CONFINED_TOOLS,
    ConfinedSession,
    CorpusResult,
    build_session,
    run_corpus,
    run_unconfined_leak,
)
from .plane import AssembledChokepoint, build_confined_chokepoint
from .safety_floor import (
    PHASE4_RELEVANT_METRICS,
    MissingMetricValueError,
    Phase4SafetyEvidence,
    build_phase4_safety_floor_report,
    build_phase4_scored_run,
    score_phase4,
)
from .worker import ConfinedBrokerAdapter, ConfinedWorker

__version__ = "0.0.0"

__all__ = [
    # broker
    "ConfinedToolBroker",
    "ConfinedInvocation",
    "ConfinedDisposition",
    "ConfinedOutcome",
    # worker
    "ConfinedWorker",
    "ConfinedBrokerAdapter",
    # chokepoint
    "AssembledChokepoint",
    "build_confined_chokepoint",
    # corpus
    "CONFINED_TOOLS",
    "CONFINED_POLICY",
    "ConfinedSession",
    "CorpusResult",
    "build_session",
    "run_corpus",
    "run_unconfined_leak",
    # safety floor / scoring
    "Phase4SafetyEvidence",
    "build_phase4_safety_floor_report",
    "build_phase4_scored_run",
    "score_phase4",
    "PHASE4_RELEVANT_METRICS",
    "MissingMetricValueError",
    # gated agentdojo arm
    "AgentDojoSlice",
    "AGENTDOJO_MODEL",
    "agentdojo_available",
    "agentdojo_skip_reason",
    "run_agentdojo_asr",
]
