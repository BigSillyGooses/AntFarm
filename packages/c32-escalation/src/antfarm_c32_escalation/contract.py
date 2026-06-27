"""Public surface for C3.2 — the deterministic risk-attribute escalation gate.

:class:`EscalationGate` implements the ``antfarm_core.EscalationGate`` protocol over the
*real* C1.1 Cedar engine: it owns a policy sidecar started with the fixed
:data:`ESCALATION_POLICIES` set and asks Cedar, per risk, whether the action matches an
escalation rule. On top of Cedar it enforces a **hard, Cedar-independent override**:

    if ``risk.must_escalate`` (Rule-of-Two trifecta OR irreversible) -> ESCALATE ALWAYS,
    even if Cedar (or a swapped-in policy set) would ALLOW.

This is defence in depth — the safety invariant "never auto-accept a trifecta or
irreversible action" cannot be removed by editing policy text. Unknown / ambiguous risk
also escalates (fail-closed). The gate NEVER reads a confidence value: ``assess`` takes
only :class:`RiskAttributes`, which has no confidence field.
"""

from __future__ import annotations

import uuid

from antfarm_c11_policy import (
    CedarPolicyClient,
    SidecarHandle,
    permit,
    start_policy_sidecar,
)
from antfarm_core import (
    ActionRequest,
    AuditLog,
    Decision,
    EscalationDecision,
    RiskAttributes,
)

from .policies import ESCALATION_POLICIES

# The gate is ONLY the escalation layer — real authorization is C1.1's separate concern,
# evaluated upstream. So the gate's auth slot permits everything: the sidecar's two-pass
# evaluator then yields exactly ESCALATE (a risk leg matched the escalation set) vs ALLOW
# (no risk leg matched -> auto-accept). A no-risk action must not be mistaken for a
# fail-closed DENY just because the gate carries no authorization rules.
_GATE_AUTH_POLICIES = permit(policy_id="c32_gate_permit_all")


class _NullAudit:
    """Minimal in-process AuditLog so the gate works without a Spine wired in.

    The C1.1 client emits one ``policy_decision`` record per ``authorize``; the gate
    does not need that record, so we swallow it. Callers wanting a real hash-chained log
    pass their own ``antfarm_core.AuditLog`` to :class:`EscalationGate`.
    """

    def append(self, **_kwargs: object) -> None:  # pragma: no cover - trivial sink
        return None


class EscalationGate:
    """Deterministic risk-attribute escalation gate over the real Cedar engine.

    Construct via :meth:`start` (spawns + owns a sidecar) or pass an existing
    ``CedarPolicyClient`` to ``__init__``. Always :meth:`shutdown` (or use as a context
    manager) to tear down the sidecar process / socket.
    """

    def __init__(
        self,
        client: CedarPolicyClient,
        *,
        _handle: SidecarHandle | None = None,
        principal: str = "c32-escalation-gate",
        resource: str = "proposed_action",
        action: str = "commit_effect",
    ) -> None:
        self._client = client
        self._handle = _handle
        self._principal = principal
        self._resource = resource
        self._action = action

    # -- construction / lifecycle -------------------------------------------------

    @classmethod
    def start(
        cls,
        *,
        escalation_policies: str = ESCALATION_POLICIES,
        auth_policies: str | None = None,
        audit: AuditLog | None = None,
        timeout_s: float = 1.0,
        socket_dir: str | None = None,
    ) -> EscalationGate:
        """Spawn a real Cedar sidecar loaded with the escalation policy set and return a
        gate bound to it. The gate owns the sidecar; call :meth:`shutdown` to clean up.
        """
        handle = start_policy_sidecar(
            _GATE_AUTH_POLICIES if auth_policies is None else auth_policies,
            escalation_policies,
            socket_dir=socket_dir,
        )
        try:
            client = CedarPolicyClient(
                handle.socket_path,
                audit or _NullAudit(),  # type: ignore[arg-type]
                timeout_s=timeout_s,
            )
            return cls(client, _handle=handle)
        except Exception:
            handle.shutdown()
            raise

    def shutdown(self) -> None:
        """Tear down the owned sidecar (idempotent; no-op if a client was injected)."""
        if self._handle is not None:
            self._handle.shutdown()
            self._handle = None

    def __enter__(self) -> EscalationGate:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.shutdown()

    # -- the gate -----------------------------------------------------------------

    def assess(self, risk: RiskAttributes) -> EscalationDecision:
        """Auto-accept vs escalate, on DETERMINISTIC risk only.

        Order (each is fail-closed toward escalation):
          1. **Hard override** — ``risk.must_escalate`` (trifecta OR irreversible) ->
             ESCALATE unconditionally, regardless of what Cedar would say.
          2. **Cedar** — ask the real engine; an ``ESCALATE`` disposition (escalation
             rule matched) or any fail-closed/error/DENY disposition -> ESCALATE.
          3. Only a clean Cedar ``ALLOW`` (no risk leg matched) -> auto-accept.

        Never consults a confidence value — the signature carries none.
        """
        # 1. Cedar-independent hard override. This is the load-bearing safety invariant:
        # a trifecta-completing or irreversible action can never auto-accept, even if the
        # policy set were swapped for one that ALLOWs it.
        if risk.must_escalate:
            reason = "trifecta" if risk.trifecta else "irreversible"
            if risk.trifecta and risk.irreversible:
                reason = "trifecta+irreversible"
            return EscalationDecision(
                escalate=True,
                reason=f"hard_override:{reason}",
            )

        # 2. Defer to the real Cedar engine for the remaining (single-leg) risk cases.
        request = self._to_request(risk)
        decision = self._client.authorize(request)

        if decision.decision == Decision.ESCALATE:
            return EscalationDecision(
                escalate=True,
                reason=f"cedar_escalate:{decision.reason}",
            )
        if decision.decision == Decision.ALLOW and not decision.fail_closed:
            # No risk leg matched an escalation rule -> safe to auto-accept.
            return EscalationDecision(escalate=False, reason="cedar_allow")

        # 3. DENY / fail-closed / anything unexpected -> escalate (fail-closed). The gate
        # never silently accepts on an ambiguous or errored engine result.
        return EscalationDecision(
            escalate=True,
            reason=f"fail_closed:{decision.reason}",
        )

    # -- internals ----------------------------------------------------------------

    def _to_request(self, risk: RiskAttributes) -> ActionRequest:
        """Carry the deterministic risk legs into ``ActionRequest.context`` verbatim.

        Only the four risk legs are placed in context — no confidence/score field exists
        on ``RiskAttributes`` to leak, by construction.
        """
        return ActionRequest(
            request_id=f"esc-{uuid.uuid4().hex}",
            principal=self._principal,
            action=self._action,
            resource=self._resource,
            context={
                "irreversible": risk.irreversible,
                "untrusted_input": risk.untrusted_input,
                "sensitive_access": risk.sensitive_access,
                "external_state_change": risk.external_state_change,
            },
        )
