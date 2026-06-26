"""The uniform System-Under-Test contract.

C0.1's harness runs *anything* that implements `SutHandle` behind one interface —
a stub agent (isolation rig), a single bounded worker (Phase 2), or a full
multi-agent team (Phase 5) — without changing the harness. The Inspect AI backend
adapts a `SutHandle` into an Inspect solver.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from antfarm_core.results import TokenUsage


class TaskInput(BaseModel):
    """One task instance presented to a SUT."""

    model_config = ConfigDict(extra="forbid")

    sample_id: str
    input: str
    target: str | None = None
    metadata: dict = Field(default_factory=dict)


class TaskOutput(BaseModel):
    """A SUT's answer to one task, with optional self-reported resource usage."""

    model_config = ConfigDict(extra="forbid")

    output: str
    usage: TokenUsage | None = None
    cost_usd: float = 0.0
    metadata: dict = Field(default_factory=dict)


@runtime_checkable
class SutHandle(Protocol):
    """A callable system under test.

    Implementations expose a stable `sut_id` and turn a `TaskInput` into a
    `TaskOutput`. Kept synchronous and side-effect-free at this layer; any tool
    use / sandboxing lives *inside* the implementation, mediated (from Phase 1) by
    the control plane.
    """

    sut_id: str

    def __call__(self, task: TaskInput) -> TaskOutput: ...
