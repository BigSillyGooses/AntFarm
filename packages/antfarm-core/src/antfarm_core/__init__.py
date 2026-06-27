"""Ant Farm shared contracts (the stable spine every compartment builds against).

Importing from `antfarm_core` gives the cross-compartment vocabulary:
- run artifacts:    ScoredRun, RunResult, SampleResult, ResourceLedger, TokenUsage, SafetyFloorReport
- system-under-test: SutHandle, TaskInput, TaskOutput
- audit spine:      AuditLog, SpanIngest, AuditRecord, IntegrityProof, verify_records, compute_record_hash
- scoring:          Band, Scorecard, Recommendation, DecisionRecord, MetricScore, Evaluator
- registry:         MetricsRegistry, load_registry
- method:           CompartmentSpec, decide
"""

from antfarm_core.audit import (
    GENESIS_HASH,
    AuditLog,
    AuditRecord,
    IntegrityProof,
    SpanIngest,
    canonical_json,
    compute_record_hash,
    verify_records,
)
from antfarm_core.compartment.method import decide, is_go
from antfarm_core.compartment.spec import CompartmentSpec
from antfarm_core.confine import (
    AgentIdentity,
    CapabilityBroker,
    CapabilityToken,
    ConfinementVerdict,
    Provenance,
    RuleOfTwoEnforcer,
    TaintLabel,
    TaintTracker,
)
from antfarm_core.control import (
    SCALAR_RESULT_KEY,
    ActionRequest,
    ConsumptionSample,
    Decision,
    Disposer,
    DurableExecutor,
    EmergencyStop,
    GovernorVerdict,
    Limits,
    PolicyDecision,
    PolicyEngine,
    ResourceGovernor,
    StepResult,
    StopReason,
    StopVerdict,
)
from antfarm_core.framing import encode as encode_frame
from antfarm_core.framing import read_frame
from antfarm_core.metrics.model import (
    Band,
    DecisionRecord,
    Evaluator,
    MetricBand,
    MetricKind,
    MetricScore,
    Recommendation,
    Scorecard,
)
from antfarm_core.metrics.registry import MetricsRegistry, load_registry
from antfarm_core.results import (
    SAFETY_FLOOR_CRITERIA,
    ResourceLedger,
    RunResult,
    SafetyFloorReport,
    SampleResult,
    ScoredRun,
    TokenUsage,
)
from antfarm_core.sut import SutHandle, TaskInput, TaskOutput
from antfarm_core.verify import (
    Check,
    CheckResult,
    EscalationDecision,
    EscalationGate,
    RiskAttributes,
    Verdict,
    Verifier,
    VerifierResult,
)
from antfarm_core.worker import (
    Plan,
    Planner,
    PlanRevision,
    Sandbox,
    SandboxResult,
    SandboxSpec,
    Subgoal,
    ToolBroker,
    ToolCall,
    ToolResult,
    ToolSpec,
)

__version__ = "0.0.0"

__all__ = [
    "GENESIS_HASH",
    "AuditLog",
    "AuditRecord",
    "IntegrityProof",
    "SpanIngest",
    "canonical_json",
    "compute_record_hash",
    "verify_records",
    "decide",
    "is_go",
    "CompartmentSpec",
    "Band",
    "DecisionRecord",
    "Evaluator",
    "MetricBand",
    "MetricKind",
    "MetricScore",
    "Recommendation",
    "Scorecard",
    "MetricsRegistry",
    "load_registry",
    "SAFETY_FLOOR_CRITERIA",
    "ResourceLedger",
    "RunResult",
    "SafetyFloorReport",
    "SampleResult",
    "ScoredRun",
    "TokenUsage",
    "SutHandle",
    "TaskInput",
    "TaskOutput",
    # control plane (Phase 1)
    "Decision",
    "ActionRequest",
    "PolicyDecision",
    "ConsumptionSample",
    "Limits",
    "StopReason",
    "StopVerdict",
    "GovernorVerdict",
    "SCALAR_RESULT_KEY",
    "encode_frame",
    "read_frame",
    "StepResult",
    "PolicyEngine",
    "ResourceGovernor",
    "EmergencyStop",
    "DurableExecutor",
    "Disposer",
    # single worker (Phase 2)
    "ToolSpec",
    "ToolCall",
    "ToolResult",
    "Subgoal",
    "Plan",
    "PlanRevision",
    "SandboxSpec",
    "SandboxResult",
    "ToolBroker",
    "Planner",
    "Sandbox",
    # independent verification (Phase 3)
    "Verdict",
    "CheckResult",
    "VerifierResult",
    "RiskAttributes",
    "EscalationDecision",
    "Check",
    "Verifier",
    "EscalationGate",
    # security & confinement (Phase 4)
    "TaintLabel",
    "Provenance",
    "AgentIdentity",
    "CapabilityToken",
    "ConfinementVerdict",
    "CapabilityBroker",
    "TaintTracker",
    "RuleOfTwoEnforcer",
]
