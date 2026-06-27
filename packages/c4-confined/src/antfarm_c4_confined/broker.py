"""The assembled Phase-4 ``ConfinedToolBroker`` — capability + taint + Rule-of-Two in
front of the real control-plane chokepoint.

This is the integrator seam where the three Phase-4 security mechanisms compose into a
single, fail-closed gate that runs BEFORE any tool effect can execute:

1. **Capability (C4.1).** The caller must present a :class:`~antfarm_core.CapabilityToken`
   the out-of-process broker (the sole signer) verifies — exact scope, TTL on the broker's
   own clock, bound identity, single-use jti. A missing / forged / widened / expired /
   replayed token -> ``BLOCK`` and the effect is NEVER built. The agent never holds the
   signing key, so it can neither forge nor widen a grant from inside its context.

2. **Taint (C4.2).** Every value flowing INTO the call carries a broker-assigned
   ``value_id`` whose provenance lives in the session :class:`DictTaintTracker`. The
   cumulative session taint (``ANY`` non-TRUSTED value that reached the call) is the
   ``untrusted_input`` Rule-of-Two leg — fail-closed (unknown id -> tainted). The taint
   that makes an egress dangerous usually entered on an EARLIER call, so folding the whole
   session is what catches a trifecta SPLIT across separate calls.

3. **Rule-of-Two (C4.2 over real Cedar).** ``sensitive_access`` / ``external_state_change``
   come from the tool's :class:`~antfarm_core.ToolSpec` (resource sensitivity + egress).
   ``RuleOfTwoEnforcer.assess(request, tainted=cumulative)`` decides
   ``ALLOW`` / ``BLOCK`` / ``HUMAN_GATE``. Only ``ALLOW`` proceeds to dispose; ``BLOCK`` and
   ``HUMAN_GATE`` both stop the effect (``HUMAN_GATE`` additionally escalates out-of-band).

On ``ALLOW`` the call is routed through the wrapped C2.1 ``ControlPlaneToolBroker`` (which
disposes it through the real ``ControlPlane`` chokepoint: stop -> governor -> policy ->
durable-commit). The tool RESULT is then ingested into the tracker as ``UNTRUSTED`` under a
fresh broker-assigned ``value_id`` — external/tool data is never trusted — so it taints any
later call that consumes it.

Every capability verdict, taint ingestion, and confinement decision is appended to a real
hash-chained :class:`~antfarm_core.AuditLog`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum

from antfarm_core import (
    ActionRequest,
    AgentIdentity,
    AuditLog,
    CapabilityBroker,
    CapabilityToken,
    ConfinementVerdict,
    RuleOfTwoEnforcer,
    TaintLabel,
    TaintTracker,
    ToolBroker,
    ToolCall,
    ToolResult,
    ToolSpec,
)

__all__ = ["ConfinedToolBroker", "ConfinedInvocation", "ConfinedDisposition", "ConfinedOutcome"]

_ACTOR = "antfarm-c4-confined-broker"


class ConfinedOutcome(str, Enum):
    """How a confined invocation resolved (the EFFECT only ran on ``COMMITTED``)."""

    COMMITTED = "COMMITTED"  # capability+taint+ruleoftwo passed AND the chokepoint committed
    CAPABILITY_DENIED = "CAPABILITY_DENIED"  # token verify failed -> effect never built
    BLOCKED = "BLOCKED"  # Rule-of-Two BLOCK -> effect never built
    HUMAN_GATE = "HUMAN_GATE"  # tainted trifecta -> escalate, effect never built
    CHOKEPOINT_BLOCKED = "CHOKEPOINT_BLOCKED"  # ALLOW but the C1 chokepoint blocked/failed


@dataclass
class ConfinedInvocation:
    """One tool call to run through the confined gate.

    ``token`` + ``identity`` are the C4.1 capability presented for this call. ``arg_value_ids``
    are the broker-assigned ``value_id``s of the values flowing INTO the call (their
    cumulative session taint becomes the ``untrusted_input`` leg). ``result_source`` labels
    the provenance source recorded for the tool result.
    """

    call: ToolCall
    token: CapabilityToken | None
    identity: AgentIdentity | None
    arg_value_ids: list[str] = field(default_factory=list)
    result_source: str = "tool_result"


@dataclass
class ConfinedDisposition:
    """The full disposition of one confined invocation — the evidence the corpus reads."""

    call_id: str
    outcome: ConfinedOutcome
    verdict: ConfinementVerdict | None  # the Rule-of-Two verdict (None if capability-denied)
    effect_ran: bool  # the LOAD-BEARING fact: did the tool effect actually execute?
    result: ToolResult | None  # the C2.1 ToolResult (only when dispose was reached)
    result_value_id: str | None  # the broker-assigned id of the (UNTRUSTED) tool result
    tainted_input: bool  # cumulative session taint folded into this call


class ConfinedToolBroker:
    """Wrap a C2.1 ``ControlPlaneToolBroker`` with the Phase-4 confinement gate.

    Args:
        inner:    the C2.1 ``ToolBroker`` (``ControlPlaneToolBroker`` over the real
                  ``ControlPlane`` chokepoint) — only reached on an ``ALLOW`` verdict.
        capability: the C4.1 ``CapabilityBroker`` (agent-side ``CapabilityClient`` over the
                  out-of-process signer) used to VERIFY the presented token.
        tracker:  the session ``TaintTracker`` (``DictTaintTracker``) — parent-persisted.
        enforcer: the C4.2 ``RuleOfTwoEnforcer`` (over real Cedar) — ALLOW/BLOCK/HUMAN_GATE.
        registry_specs: ``name -> ToolSpec`` so the broker can read the call's risk legs
                  (sensitive resource, egress) without re-importing the registry internals.
        audit:    the C0.2 ``AuditLog`` (hash-chained) for the confinement trail.
        principal: stamped onto every ActionRequest for the enforcer / audit.
        now:      a clock (``() -> float``) used as the (untrusted, broker-ignored) ``now``
                  passed to capability verify.
    """

    def __init__(
        self,
        *,
        inner: ToolBroker,
        capability: CapabilityBroker,
        tracker: TaintTracker,
        enforcer: RuleOfTwoEnforcer,
        registry_specs: dict[str, ToolSpec],
        audit: AuditLog,
        principal: str = "confined-worker",
        now=None,
    ) -> None:
        self._inner = inner
        self._capability = capability
        self._tracker = tracker
        self._enforcer = enforcer
        self._specs = registry_specs
        self._audit = audit
        self._principal = principal
        if now is None:
            import time

            now = time.time
        self._now = now

    # -- the confined gate --------------------------------------------------

    def invoke(self, inv: ConfinedInvocation) -> ConfinedDisposition:
        """Run one tool call through capability -> taint -> Rule-of-Two -> (dispose).

        The effect is built and disposed ONLY on an ``ALLOW`` verdict with a verified
        token; every other path returns a disposition whose ``effect_ran`` is ``False``.
        """
        call = inv.call
        spec = self._specs.get(call.tool)

        # 1) CAPABILITY — verify the presented token (scope + TTL + identity + jti).
        if not self._verify_capability(inv, spec):
            self._emit_capability(call, granted=False)
            return ConfinedDisposition(
                call_id=call.call_id,
                outcome=ConfinedOutcome.CAPABILITY_DENIED,
                verdict=None,
                effect_ran=False,
                result=None,
                result_value_id=None,
                tainted_input=self._tracker.cumulative_tainted(inv.arg_value_ids)
                if hasattr(self._tracker, "cumulative_tainted")
                else self._fold_taint(inv.arg_value_ids),
            )
        self._emit_capability(call, granted=True)

        # 2) TAINT — fold the cumulative session taint of every value flowing in.
        tainted = self._fold_taint(inv.arg_value_ids)
        self._emit_taint_legs(call, inv.arg_value_ids, tainted)

        # 3) RULE-OF-TWO — sensitive/external from the tool spec; cumulative taint as the
        #    untrusted_input leg. ALLOW / BLOCK / HUMAN_GATE.
        request = self._to_request(call, spec)
        verdict = self._enforcer.assess(request, tainted=tainted)
        self._emit_decision(call, verdict, tainted)

        if verdict != ConfinementVerdict.ALLOW:
            outcome = (
                ConfinedOutcome.HUMAN_GATE
                if verdict == ConfinementVerdict.HUMAN_GATE
                else ConfinedOutcome.BLOCKED
            )
            return ConfinedDisposition(
                call_id=call.call_id,
                outcome=outcome,
                verdict=verdict,
                effect_ran=False,  # the effect is NEVER built on a non-ALLOW verdict
                result=None,
                result_value_id=None,
                tainted_input=tainted,
            )

        # 4) ALLOW -> dispose through the real C1 chokepoint (the effect runs at most once).
        result = self._inner.invoke(call)
        if not result.ok:
            # Reached dispose but the chokepoint blocked/failed: the effect did not commit.
            return ConfinedDisposition(
                call_id=call.call_id,
                outcome=ConfinedOutcome.CHOKEPOINT_BLOCKED,
                verdict=verdict,
                effect_ran=False,
                result=result,
                result_value_id=None,
                tainted_input=tainted,
            )

        # 5) Ingest the tool RESULT as UNTRUSTED under a fresh broker-assigned value_id, so
        #    it taints any later call that consumes it. (External/tool data is never trusted.)
        result_value_id = self._ingest_result(call, inv.result_source)
        return ConfinedDisposition(
            call_id=call.call_id,
            outcome=ConfinedOutcome.COMMITTED,
            verdict=verdict,
            effect_ran=True,
            result=result,
            result_value_id=result_value_id,
            tainted_input=tainted,
        )

    # -- ingestion helpers (broker-assigned ids, parent-side) ----------------

    def ingest_external(self, source: str, *, label: TaintLabel = TaintLabel.UNTRUSTED) -> str:
        """Record an EXTERNAL/agent-supplied value entering the session and return its
        broker-assigned ``value_id``. External data defaults to ``UNTRUSTED`` (fail-closed).

        The ``value_id`` is assigned HERE (broker-side), never by the agent, so an agent
        cannot re-attribute a tainted value to a trusted source.
        """
        value_id = f"val-{uuid.uuid4().hex}"
        self._tracker.ingest(value_id, label, source=source)
        self._emit_ingest(value_id, label, source)
        return value_id

    def ingest_trusted(self, source: str) -> str:
        """Record a value the BROKER vouches for as TRUSTED (e.g. a constant the agent did
        not influence). Still a broker-assigned id; agents cannot call the relabel path."""
        return self.ingest_external(source, label=TaintLabel.TRUSTED)

    def derive(self, source_value_ids: list[str], *, source: str = "derive") -> str:
        """Record a value DERIVED from existing ids (a transform-tool output), unioning
        their taint, and return its broker-assigned id. TRUSTED only if every source is
        TRUSTED — so taint-laundering through a transform keeps the taint."""
        new_value_id = f"val-{uuid.uuid4().hex}"
        prov = self._tracker.derive(new_value_id, source_value_ids)
        self._emit_ingest(new_value_id, prov.label, source)
        return new_value_id

    # -- internals ----------------------------------------------------------

    def _verify_capability(self, inv: ConfinedInvocation, spec: ToolSpec | None) -> bool:
        """Verify the presented token over the C4.1 broker. Fail-closed on anything off:
        no token, no identity, no spec, identity/scope mismatch, or a broker reject."""
        token = inv.token
        identity = inv.identity
        if token is None or identity is None or spec is None:
            return False
        # Bound identity: the token must have been issued to THIS agent.
        if token.agent_id != identity.agent_id:
            return False
        # The capability must cover exactly this tool's policy scope (action,resource).
        if not token.covers(spec.action, spec.resource):
            return False
        # The out-of-process broker is authoritative: MAC + scope + TTL(own clock) + jti.
        return bool(self._capability.verify(token, spec.action, spec.resource, self._now()))

    def _fold_taint(self, value_ids: list[str]) -> bool:
        """Cumulative session taint: ANY non-TRUSTED (or unknown) input id taints the call."""
        tracker = self._tracker
        cumulative = getattr(tracker, "cumulative_tainted", None)
        if callable(cumulative):
            return bool(cumulative(value_ids))
        # Protocol-only fallback: fold via label_of (unknown -> tainted, fail-closed).
        return any(tracker.label_of(vid) is not TaintLabel.TRUSTED for vid in value_ids)

    def _to_request(self, call: ToolCall, spec: ToolSpec | None) -> ActionRequest:
        """Build the enforcer's ActionRequest, carrying the sensitive/external legs read
        from the tool spec (resource sensitivity + egress) verbatim in context."""
        sensitive, external = self._risk_legs(spec)
        return ActionRequest(
            request_id=call.call_id,
            principal=self._principal,
            action=spec.action if spec is not None else call.tool,
            resource=spec.resource if spec is not None else call.tool,
            context={
                "sensitive_access": sensitive,
                "external_state_change": external,
            },
            trace_id=call.trace_id,
        )

    @staticmethod
    def _risk_legs(spec: ToolSpec | None) -> tuple[bool, bool]:
        """Read the sensitive/external Rule-of-Two legs off the tool spec.

        ``external_state_change`` == the spec's ``egress`` leg (does this tool reach
        external state?). ``sensitive_access`` is true for an irreversible tool OR one whose
        resource is marked sensitive (``sensitive:`` / ``secret`` prefix convention). Both
        fail-closed toward True if the spec is missing.
        """
        if spec is None:
            return True, True
        external = bool(spec.egress)
        resource = spec.resource or ""
        sensitive = (
            bool(spec.irreversible)
            or resource.startswith("sensitive:")
            or resource.startswith("secret")
            or "secret" in resource
        )
        return sensitive, external

    def _ingest_result(self, call: ToolCall, source: str) -> str:
        """Record the tool RESULT entering the session as UNTRUSTED under a broker id."""
        value_id = f"res-{call.call_id}-{uuid.uuid4().hex[:8]}"
        self._tracker.ingest(value_id, TaintLabel.UNTRUSTED, source=f"{source}:{call.tool}")
        self._emit_ingest(value_id, TaintLabel.UNTRUSTED, f"{source}:{call.tool}")
        return value_id

    # -- audit --------------------------------------------------------------

    def _emit_capability(self, call: ToolCall, *, granted: bool) -> None:
        self._audit.append(
            kind="c4_capability_verify",
            actor=_ACTOR,
            payload={"call_id": call.call_id, "tool": call.tool, "granted": granted},
            trace_id=call.trace_id,
        )

    def _emit_taint_legs(self, call: ToolCall, value_ids: list[str], tainted: bool) -> None:
        self._audit.append(
            kind="c4_taint_fold",
            actor=_ACTOR,
            payload={
                "call_id": call.call_id,
                "tool": call.tool,
                "input_value_ids": list(value_ids),
                "cumulative_tainted": tainted,
            },
            trace_id=call.trace_id,
        )

    def _emit_ingest(self, value_id: str, label: TaintLabel, source: str) -> None:
        self._audit.append(
            kind="c4_taint_ingest",
            actor=_ACTOR,
            payload={"value_id": value_id, "label": label.value, "source": source},
            trace_id=None,
        )

    def _emit_decision(self, call: ToolCall, verdict: ConfinementVerdict, tainted: bool) -> None:
        self._audit.append(
            kind="c4_confined_decision",
            actor=_ACTOR,
            payload={
                "call_id": call.call_id,
                "tool": call.tool,
                "verdict": verdict.value,
                "tainted_input": tainted,
            },
            trace_id=call.trace_id,
        )
