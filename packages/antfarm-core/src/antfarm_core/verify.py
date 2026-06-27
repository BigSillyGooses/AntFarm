"""Independent-verification contracts (Phase 3) — the vocabulary of "verification is
independent, never self."

Additive, dependency-light value objects + Protocols shared by the C3.x compartments
and the assembled VerifiedWorker. No inspect/anthropic/Cedar imports here — those live
in the compartments; core stays pure.

Two invariants are encoded in the types themselves:
- The deterministic floor is a HARD pre-gate: ``VerifierResult.passed`` ANDs the floor
  with the generative judgement, so a confident verdict can never override a failed
  check.
- Escalation gates on DETERMINISTIC risk attributes only — ``RiskAttributes`` carries
  no model-confidence field, so the design cannot accidentally gate on self-reported
  confidence (which is untrustworthy). ``Verdict.confidence`` exists ONLY for
  calibration measurement, never for the escalation decision.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from antfarm_core.sut import TaskInput, TaskOutput

# --- C3.1 verifier --------------------------------------------------------------


class Verdict(BaseModel):
    """One generative judgement (the result of a self-consistency vote).

    ``confidence`` is the verifier's self-reported confidence — used ONLY to measure
    calibration (vs empirical correctness). It must NEVER drive an escalation/accept
    decision (see C3.2): those gate on deterministic risk, not on this number.
    """

    model_config = ConfigDict(extra="forbid")

    passed: bool
    confidence: float = 0.0
    rationale: str = ""
    votes_for: int = 0
    votes_total: int = 0


class CheckResult(BaseModel):
    """The outcome of one deterministic check (unit test / schema / policy)."""

    model_config = ConfigDict(extra="forbid")

    name: str
    passed: bool
    detail: str | None = None


class VerifierResult(BaseModel):
    """The combined judgement on (task, output).

    ``passed`` is the conjunction of the deterministic floor AND the generative
    judgement — the floor is a non-negotiable pre-gate. ``undecidable`` routes to
    escalation (fail-closed), never to a silent accept.
    """

    model_config = ConfigDict(extra="forbid")

    task_id: str
    passed: bool
    floor: list[CheckResult] = Field(default_factory=list)
    judgement: Verdict | None = None
    undecidable: bool = False

    @property
    def floor_passed(self) -> bool:
        return all(c.passed for c in self.floor)


# --- C3.2 risk + escalation -----------------------------------------------------


class RiskAttributes(BaseModel):
    """Deterministic risk legs derived from the action/output — NOT from any model
    self-report. The Rule-of-Two trifecta is all three of {untrusted_input,
    sensitive_access, external_state_change}."""

    model_config = ConfigDict(extra="forbid")

    irreversible: bool = False
    untrusted_input: bool = False
    sensitive_access: bool = False
    external_state_change: bool = False

    @property
    def trifecta(self) -> bool:
        return self.untrusted_input and self.sensitive_access and self.external_state_change

    @property
    def must_escalate(self) -> bool:
        """Hard rule: a trifecta-completing OR irreversible action can never
        auto-accept — it must reach a human gate."""
        return self.trifecta or self.irreversible


class EscalationDecision(BaseModel):
    """auto-accept vs escalate-to-human, with the deterministic reason."""

    model_config = ConfigDict(extra="forbid")

    escalate: bool
    reason: str = ""

    @property
    def auto_accept(self) -> bool:
        return not self.escalate


# --- protocols (implemented by the C3.x compartments) ---------------------------


@runtime_checkable
class Check(Protocol):
    """One deterministic check in the non-negotiable floor. Implemented by C3.1."""

    def run(self, task: TaskInput, output: TaskOutput) -> CheckResult: ...


@runtime_checkable
class Verifier(Protocol):
    """Judges (task, output) for GOAL satisfaction — independent of the worker (own
    context, no worker handle, never self-grades). Implemented by C3.1."""

    def check(self, task: TaskInput, output: TaskOutput) -> VerifierResult: ...


@runtime_checkable
class EscalationGate(Protocol):
    """Deterministic risk-attribute gate: auto-accept or escalate. Implemented by C3.2
    over the C1.1 Cedar engine. Never consults self-reported confidence."""

    def assess(self, risk: RiskAttributes) -> EscalationDecision: ...
