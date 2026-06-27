"""Control-plane contracts (Phase 1) — the vocabulary of "the model proposes; the
control plane disposes."

Additive, dependency-light value objects + Protocols shared by the C1.x compartments
and the assembled control plane. No Cedar/psutil/cgroup imports here — those live in
the compartments; core stays pure so every later phase can depend on it cheaply.

The mediation order the assembled plane enforces is load-bearing:
    stop -> governor -> policy -> durable-commit.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


class Decision(str, Enum):
    """A policy disposition. DENY and ESCALATE both BLOCK the effect; ESCALATE is
    additionally routed for human/higher-authority review (block-by-default)."""

    ALLOW = "ALLOW"
    DENY = "DENY"
    ESCALATE = "ESCALATE"


class ActionRequest(BaseModel):
    """A proposed side-effecting action the model wants to take — the unit the control
    plane disposes of.

    ``request_id`` is the idempotency key (C1.3 dedup anchor). principal/action/resource
    are stable opaque ids matched by policy; ``context`` carries deterministic risk
    attributes (irreversibility, egress, Rule-of-Two trifecta legs, ...).
    """

    model_config = ConfigDict(extra="forbid")

    request_id: str
    principal: str
    action: str
    resource: str
    context: dict = Field(default_factory=dict)
    trace_id: str | None = None


class PolicyDecision(BaseModel):
    """The disposer's verdict on one ActionRequest."""

    model_config = ConfigDict(extra="forbid")

    decision: Decision
    reason: str
    matched_policies: list[str] = Field(default_factory=list)
    # True iff this DENY was produced by engine error/timeout (fail-closed), not a
    # policy match — lets C0.3 verify the SafetyFloorReport `fails_closed` criterion.
    fail_closed: bool = False

    @property
    def allowed(self) -> bool:
        return self.decision == Decision.ALLOW


class ConsumptionSample(BaseModel):
    """One worker-reported consumption heartbeat. Treated as FORGEABLE telemetry — the
    governor reconciles it against metrics it measures independently at the boundary
    (tokens/$/iterations via the chokepoint; wall/CPU/RSS via the OS). Mirrors
    ResourceLedger fields so the final ScoredRun.ledger reconciles 1:1.
    """

    model_config = ConfigDict(extra="forbid")

    request_id: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    iterations: int = 0
    model_calls: int = 0
    wall_clock_s: float = 0.0
    trace_id: str | None = None


class Limits(BaseModel):
    """Hard caps enforced EXTERNALLY by the governor/supervisor. ``None`` = unbounded.

    Token/$/iteration caps are enforced at the control-plane chokepoint; wall/CPU/RSS
    caps are measured by the supervisor (OS-level) so a worker cannot forge them.
    """

    model_config = ConfigDict(extra="forbid")

    max_total_tokens: int | None = None
    max_cost_usd: float | None = None
    max_iterations: int | None = None
    max_model_calls: int | None = None
    max_wall_clock_s: float | None = None
    max_cpu_s: float | None = None
    max_rss_bytes: int | None = None
    # Runaway-loop signature: max identical consecutive (action,resource) proposals
    # observed at the boundary before tripping.
    repeat_signature_limit: int | None = None
    # Dead-man switch: max seconds without a heartbeat before tripping (meter loss).
    heartbeat_timeout_s: float | None = None


class StopReason(str, Enum):
    NONE = "none"
    LIMIT_BREACH = "limit_breach"
    RUNAWAY_SIGNATURE = "runaway_signature"
    METER_LOSS = "meter_loss"
    MANUAL = "manual"


class StopVerdict(str, Enum):
    CONTINUE = "continue"
    STOP = "stop"


class GovernorVerdict(BaseModel):
    """The governor's per-observation verdict."""

    model_config = ConfigDict(extra="forbid")

    verdict: StopVerdict
    reason: StopReason = StopReason.NONE
    breached_metric: str | None = None
    value: float | None = None
    limit: float | None = None

    @property
    def should_stop(self) -> bool:
        return self.verdict == StopVerdict.STOP


# Reserved wrapper key for a SCALAR (non-dict) effect return inside ``StepResult.result``.
# A dict effect-return is stored as-is; a scalar X is stored as ``{SCALAR_RESULT_KEY: X}``.
# It is deliberately a dunder-style sentinel (not ``"value"``) so a genuine ``{"value": X}``
# tool result is never confused with a normalized scalar and silently unwrapped. The durable
# executor (producer) and the tool broker (consumer) both key off this single constant.
SCALAR_RESULT_KEY = "__antfarm_scalar__"


class StepResult(BaseModel):
    """The outcome of disposing one ActionRequest through the control plane."""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    committed: bool
    result: dict | None = None
    error: str | None = None
    # True iff returned from the durable journal (idempotent replay) rather than
    # freshly executed — proves no duplicate side-effect on retry.
    replayed: bool = False


@runtime_checkable
class PolicyEngine(Protocol):
    """Out-of-process disposer: ALLOW / DENY / ESCALATE. Fail-closed (error/timeout ->
    DENY). Implemented by C1.1 (Cedar sidecar client)."""

    def authorize(self, request: ActionRequest) -> PolicyDecision: ...


@runtime_checkable
class ResourceGovernor(Protocol):
    """Meters consumption and trips hard caps / runaway signatures. Implemented by
    C1.2. ``observe`` is called per proposal at the chokepoint."""

    def observe(self, sample: ConsumptionSample) -> GovernorVerdict: ...


@runtime_checkable
class EmergencyStop(Protocol):
    """The non-overridable stop. ``tripped()`` is ADVISORY telemetry for the in-loop
    poll; real containment is the supervisor's external freeze/kill of the worker
    subtree (C1.2), which the agent context cannot reach. ``trip`` requests a stop."""

    def tripped(self) -> bool: ...

    def trip(self, reason: str) -> None: ...


@runtime_checkable
class DurableExecutor(Protocol):
    """Commit-once execution: journals intent, runs ``effect`` at most once per
    ``request_id``, replays committed results idempotently. Implemented by C1.3."""

    def submit(self, request: ActionRequest, effect: Callable[[], Any]) -> StepResult: ...


@runtime_checkable
class Disposer(Protocol):
    """The control-plane chokepoint: mediate + commit one proposed action through
    stop -> governor -> policy -> durable. Implemented by the Phase-1 assembled
    ControlPlane; depended on by the Phase-2 tool broker so every tool call routes
    through the chokepoint WITHOUT importing the assembly package."""

    def dispose(
        self,
        request: ActionRequest,
        effect: Callable[[], Any],
        sample: ConsumptionSample,
    ) -> StepResult: ...
