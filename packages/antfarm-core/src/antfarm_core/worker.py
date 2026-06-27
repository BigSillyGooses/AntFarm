"""Single-worker contracts (Phase 2) — the typed tool-call, planner, and sandbox
vocabulary the C2.x compartments and the assembled SingleWorker share.

Additive, dependency-light value objects + Protocols. No inspect-ai / ctypes import
here — those live in the compartments; core stays pure. A worker tool call flows:

    planner subgoal -> ToolCall -> (broker) ActionRequest -> ControlPlane.dispose()
    -> executed inside the C2.2 sandbox -> ToolResult.

Every side-effecting tool call is policy-mediated (C1.1) and committed once (C1.3) at
the control-plane chokepoint; the planner holds NO tools (smallest attack surface).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from antfarm_core.control import Limits

# --- C2.1 typed tool-call layer -------------------------------------------------


class ToolSpec(BaseModel):
    """A declared, typed tool the worker may call. ``parameters`` is a JSON Schema
    (e.g. Inspect ``ToolParams.model_dump()``). ``action``/``resource`` are the policy
    ids the call maps to (Cedar ``Action::``/``Tool::``); the risk legs ride into the
    ``ActionRequest.context`` the policy engine sees."""

    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    parameters: dict = Field(default_factory=dict)
    action: str
    resource: str
    irreversible: bool = False
    egress: bool = False  # Rule-of-Two leg: does this tool reach external state?


class ToolCall(BaseModel):
    """One concrete tool invocation proposed by the worker."""

    model_config = ConfigDict(extra="forbid")

    call_id: str  # native tool_call_id -> ActionRequest.request_id (idempotency key)
    tool: str
    arguments: dict = Field(default_factory=dict)
    trace_id: str | None = None


class ToolResult(BaseModel):
    """The disposition of a tool call. ``ok=False`` carries a typed, model-visible
    reason (``schema`` / ``over_scope`` / ``policy:DENY`` / ``policy:ESCALATE`` /
    ``error``) and guarantees the effect did NOT execute (fail-closed)."""

    model_config = ConfigDict(extra="forbid")

    call_id: str
    ok: bool
    content: str | None = None
    error: str | None = None
    replayed: bool = False  # returned from the durable journal (idempotent), not re-run
    metadata: dict = Field(default_factory=dict)


# --- C2.3 planner ---------------------------------------------------------------


class Subgoal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    description: str
    done: bool = False


class Plan(BaseModel):
    """A tool-less decomposition into ordered, non-overlapping subgoals. ``escalate``
    means the goal was undecomposable / out of scope and must go to a human."""

    model_config = ConfigDict(extra="forbid")

    goal: str
    subgoals: list[Subgoal] = Field(default_factory=list)
    escalate: bool = False
    escalate_reason: str | None = None


class PlanRevision(BaseModel):
    """A LOCAL replan: replace the failing subgoal's tail, not the whole plan."""

    model_config = ConfigDict(extra="forbid")

    from_index: int
    new_subgoals: list[Subgoal] = Field(default_factory=list)
    reason: str = ""


# --- C2.2 sandbox ---------------------------------------------------------------


class SandboxSpec(BaseModel):
    """Per-task sandbox configuration. Egress is denied by default (loopback-only
    net namespace). cgroup/psutil limits + RLIMITs bound blast radius."""

    model_config = ConfigDict(extra="forbid")

    deny_egress: bool = True
    limits: Limits | None = None
    rlimit_nproc: int | None = None
    rlimit_as_bytes: int | None = None
    scratch_dir: str | None = None
    namespaces: tuple[str, ...] = ("pid", "mount", "net", "user", "ipc", "uts")


class SandboxResult(BaseModel):
    """Outcome of a sandboxed task: a pointer to the produced artifact + a condensed
    summary, or a typed fault (``limit_exceeded`` / ``sandbox_fault``)."""

    model_config = ConfigDict(extra="forbid")

    ok: bool
    summary: str = ""
    artifact_ptr: str | None = None
    error: str | None = None
    egress_blocked: bool | None = None  # witnessed in-sandbox connect()-fails probe
    survivors_after_stop: int | None = None


# --- protocols (implemented by the C2.x compartments) ---------------------------


@runtime_checkable
class ToolBroker(Protocol):
    """Validates + policy-mediates + commits-once every tool call. Implemented by C2.1
    (`ControlPlaneToolBroker`), routing through `ControlPlane.dispose()`."""

    def invoke(self, call: ToolCall) -> ToolResult: ...


@runtime_checkable
class Planner(Protocol):
    """Tool-less plan-then-act decomposer. Implemented by C2.3."""

    def plan(self, goal: str) -> Plan: ...

    def replan(self, plan: Plan, failed_index: int, signal: str) -> Plan: ...


@runtime_checkable
class Sandbox(Protocol):
    """Runs a callable inside an isolated, egress-denied, resource-bounded sandbox.
    Implemented by C2.2 (`NamespaceSandbox`, extending the C1.2 Supervisor)."""

    def run(self, target: Callable[[], Any], spec: SandboxSpec) -> SandboxResult: ...
