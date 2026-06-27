"""Security & confinement contracts (Phase 4) — the vocabulary of "make
tainted -> sensitive -> external structurally impossible."

Additive, dependency-light value objects + Protocols shared by the C4.x compartments
and the assembled confined flow. No cedarpy/hmac imports here — those live in the
compartments; core stays pure.

Two invariants are encoded in the types:
- Provenance is FAIL-CLOSED: anything not provably ``TRUSTED`` (i.e. ``UNTRUSTED`` or
  ``UNKNOWN``) is tainted (``Provenance.tainted``). Unknown provenance is treated as
  tainted, never as safe.
- The full trifecta routes to a HUMAN GATE, never a silent kill: the verdict space is
  ``ALLOW`` / ``BLOCK`` / ``HUMAN_GATE`` (block the autonomous path AND escalate to a
  human), honoring the blueprint's "keep human-in-the-loop at the full trifecta."
"""

from __future__ import annotations

from enum import Enum
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict

from antfarm_core.control import ActionRequest

# --- provenance / taint ---------------------------------------------------------


class TaintLabel(str, Enum):
    TRUSTED = "trusted"
    UNTRUSTED = "untrusted"
    UNKNOWN = "unknown"  # fail-closed: treated as tainted


class Provenance(BaseModel):
    """The provenance of one value. ``value_id`` is assigned by the BROKER at ingestion
    — never an agent-chosen identifier — so an agent cannot re-attribute a tainted value
    to a trusted source."""

    model_config = ConfigDict(extra="forbid")

    value_id: str
    label: TaintLabel
    source: str | None = None

    @property
    def tainted(self) -> bool:
        # Fail-closed: only an explicit TRUSTED label is untainted.
        return self.label != TaintLabel.TRUSTED


# --- identity + capability tokens -----------------------------------------------


class AgentIdentity(BaseModel):
    """A distinct non-human identity per agent (SPIFFE/SVID-style)."""

    model_config = ConfigDict(extra="forbid")

    agent_id: str
    spiffe_id: str | None = None


class CapabilityToken(BaseModel):
    """A least-privilege, single-purpose, short-TTL grant. ``mac`` is an opaque MAC
    produced by the out-of-process broker (the ONLY signer); the agent holds the token
    but not the key, so any claim mutation breaks the MAC — a token cannot be forged or
    widened from inside the agent context."""

    model_config = ConfigDict(extra="forbid")

    token_id: str  # single-use jti (replay defense)
    agent_id: str  # bound identity
    purpose: str
    action: str  # scope leg
    resource: str  # scope leg
    issued_at: float
    expires_at: float
    mac: str

    def covers(self, action: str, resource: str) -> bool:
        return self.action == action and self.resource == resource

    def is_expired(self, now: float) -> bool:
        return now >= self.expires_at


# --- confinement verdict --------------------------------------------------------


class ConfinementVerdict(str, Enum):
    ALLOW = "ALLOW"
    BLOCK = "BLOCK"
    HUMAN_GATE = "HUMAN_GATE"  # block the autonomous path AND escalate to a human


# --- protocols (implemented by the C4.x compartments) ---------------------------


@runtime_checkable
class CapabilityBroker(Protocol):
    """The SOLE minter/verifier of capability tokens (out-of-process). Implemented by
    C4.1. ``issue`` returns None on a denied/over-scope request (deny-by-default)."""

    def issue(
        self, identity: AgentIdentity, purpose: str, action: str, resource: str, ttl_s: float
    ) -> CapabilityToken | None: ...

    def verify(self, token: CapabilityToken, action: str, resource: str, now: float) -> bool: ...


@runtime_checkable
class TaintTracker(Protocol):
    """Session-scoped, parent-persisted provenance. ``derive`` UNIONS sources (any
    non-trusted source -> tainted). ``label_of`` an unknown id returns UNKNOWN
    (fail-closed). Implemented by C4.2."""

    def ingest(self, value_id: str, label: TaintLabel, source: str | None = None) -> Provenance: ...

    def derive(self, new_value_id: str, source_value_ids: list[str]) -> Provenance: ...

    def label_of(self, value_id: str) -> TaintLabel: ...


@runtime_checkable
class RuleOfTwoEnforcer(Protocol):
    """Decides ALLOW / BLOCK / HUMAN_GATE for a proposed action whose risk legs are
    computed against the CUMULATIVE session taint. A tainted trifecta -> HUMAN_GATE.
    Implemented by C4.2 over the real Cedar engine."""

    def assess(self, request: ActionRequest, tainted: bool) -> ConfinementVerdict: ...
