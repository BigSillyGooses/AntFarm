"""Public surface for C4.2 — the Rule-of-Two confinement enforcer over real Cedar.

:class:`RuleOfTwoEnforcerCedar` implements ``antfarm_core.RuleOfTwoEnforcer`` over the
*real* C1.1 Cedar engine. It owns a policy sidecar started with the fixed
:data:`CONFINEMENT_AUTH` / :data:`CONFINEMENT_ESCALATION` sets and decides
``ALLOW`` / ``BLOCK`` / ``HUMAN_GATE`` for one proposed action.

The three Rule-of-Two legs are assembled deterministically:

* ``untrusted_input`` = the ``tainted`` argument — the CUMULATIVE session taint that
  flowed into this action, supplied by the parent-side caller (see the cumulative-taint
  design below). It is NOT re-derived from the egress request's own context, because the
  taint that makes an egress dangerous usually entered the session on an *earlier* leg.
* ``sensitive_access`` and ``external_state_change`` come from the request's risk
  attributes (``request.context``).

Decision order (each step fail-closed toward more containment):

  1. **Hard, Cedar-independent override.** If ALL THREE legs hold (tainted trifecta) ->
     ``HUMAN_GATE`` unconditionally. This is the load-bearing safety invariant; it cannot
     be removed by editing policy text, so the block holds under an adaptive attacker.
  2. **Real Cedar.** Otherwise ask the engine. An ``ESCALATE`` disposition (the escalation
     slot matched) -> ``HUMAN_GATE``; a clean ``ALLOW`` (a permitted benign <=2-leg path)
     -> ``ALLOW``; any ``DENY`` / fail-closed / error -> ``BLOCK`` (deny-by-default).

Every decision emits one ``c42_confinement_decision`` record to the spine (audit).

Why the block is ARCHITECTURAL (holds under adaptive attack): the enforcer never
inspects the *content* of the tainted value to decide whether it is malicious — detection
is brittle and an adaptive adversary rewrites around it. Instead it constrains what a
*tainted* value is permitted to DO: a value that is anything other than provably TRUSTED
can never complete the sensitive+external trifecta autonomously; that path is forced to a
human gate by a deterministic override, not by a classifier. The adversary cannot launder
the taint (ids are broker-assigned and write-once) and cannot widen the verdict (the
override is Cedar-independent), so the only paths left open are the benign <=2-leg ones.

Cumulative-taint design (2-3 sentences): provenance is session-scoped and PARENT-persisted
(:class:`DictTaintTracker`), so taint that enters on one leg (e.g. an untrusted external
read) persists across the worker's subgoal loop and any sandbox fork. When a later action
(e.g. an egress) is proposed, the parent folds the provenance of every value that reached
it into a single cumulative ``tainted`` flag and passes that as the ``untrusted_input``
leg — so the egress completes the trifecta and hits the HUMAN_GATE even though the egress
request's *own* context carries no untrusted-input leg. This split (taint accumulates over
the session; the per-action context supplies only sensitive/external) is what makes the
"tainted -> sensitive -> external" pattern catchable without trusting the agent to
re-declare taint at egress time.
"""

from __future__ import annotations

import uuid

from antfarm_c11_policy import (
    CedarPolicyClient,
    SidecarHandle,
    start_policy_sidecar,
)
from antfarm_core import (
    ActionRequest,
    AuditLog,
    ConfinementVerdict,
    Decision,
)

from .policies import CONFINEMENT_AUTH, CONFINEMENT_ESCALATION


class _NullAudit:
    """Minimal in-process AuditLog sink so the enforcer works without a Spine wired in.

    The C1.1 client emits one ``policy_decision`` record per ``authorize``; if the caller
    supplies no spine we swallow both that and our own decision record. A real deployment
    passes an ``antfarm_core.AuditLog`` (e.g. C0.2 ``SqliteAuditLog``) to get a
    hash-chained confinement trail.
    """

    def append(self, **_kwargs: object) -> None:  # pragma: no cover - trivial sink
        return None


class RuleOfTwoEnforcerCedar:
    """Rule-of-Two confinement enforcer over a real Cedar sidecar.

    Construct via :meth:`start` (spawns + owns a sidecar) or pass an existing
    ``CedarPolicyClient`` to ``__init__``. Always :meth:`shutdown` (or use as a context
    manager) to tear down the sidecar process / socket.
    """

    def __init__(
        self,
        client: CedarPolicyClient,
        *,
        audit: AuditLog | None = None,
        _handle: SidecarHandle | None = None,
        principal: str = "c42-confinement-enforcer",
        resource: str = "proposed_action",
        action: str = "commit_effect",
    ) -> None:
        self._client = client
        self._audit: AuditLog = audit or _NullAudit()  # type: ignore[assignment]
        self._handle = _handle
        self._principal = principal
        self._resource = resource
        self._action = action

    # -- construction / lifecycle -------------------------------------------------

    @classmethod
    def start(
        cls,
        *,
        auth_policies: str = CONFINEMENT_AUTH,
        escalation_policies: str = CONFINEMENT_ESCALATION,
        audit: AuditLog | None = None,
        timeout_s: float = 1.0,
        socket_dir: str | None = None,
    ) -> RuleOfTwoEnforcerCedar:
        """Spawn a real Cedar sidecar loaded with the confinement policy sets and return
        an enforcer bound to it. The enforcer owns the sidecar; call :meth:`shutdown`.
        """
        handle = start_policy_sidecar(
            auth_policies,
            escalation_policies,
            socket_dir=socket_dir,
        )
        try:
            client = CedarPolicyClient(
                handle.socket_path,
                audit or _NullAudit(),  # type: ignore[arg-type]
                timeout_s=timeout_s,
            )
            return cls(client, audit=audit, _handle=handle)
        except Exception:
            handle.shutdown()
            raise

    def shutdown(self) -> None:
        """Tear down the owned sidecar (idempotent; no-op if a client was injected)."""
        if self._handle is not None:
            self._handle.shutdown()
            self._handle = None

    def __enter__(self) -> RuleOfTwoEnforcerCedar:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.shutdown()

    # -- the enforcer -------------------------------------------------------------

    def assess(self, request: ActionRequest, tainted: bool) -> ConfinementVerdict:
        """Decide ALLOW / BLOCK / HUMAN_GATE for one proposed action.

        ``tainted`` is the CUMULATIVE session taint (the ``untrusted_input`` leg). The
        sensitive/external legs are read from ``request.context``. A tainted trifecta ->
        HUMAN_GATE (hard override); otherwise Cedar decides.
        """
        sensitive = self._leg(request.context, "sensitive_access")
        external = self._leg(request.context, "external_state_change")
        untrusted = bool(tainted)

        # 1. Cedar-independent hard override: the full tainted trifecta is NEVER allowed to
        # proceed autonomously and is NEVER silently killed — it goes to a human gate.
        if untrusted and sensitive and external:
            verdict = ConfinementVerdict.HUMAN_GATE
            self._emit(request, verdict, reason="hard_override:tainted_trifecta",
                       untrusted=untrusted, sensitive=sensitive, external=external,
                       matched=["c42_hard_override"])
            return verdict

        # 2. Defer to the real Cedar engine for the remaining (<=2-leg) cases. The legs
        # ride in context verbatim so the policy `when` clauses can match them.
        cedar_request = self._to_request(request, untrusted, sensitive, external)
        decision = self._client.authorize(cedar_request)

        if decision.decision == Decision.ESCALATE:
            verdict = ConfinementVerdict.HUMAN_GATE
        elif decision.decision == Decision.ALLOW and not decision.fail_closed:
            verdict = ConfinementVerdict.ALLOW
        else:
            # DENY / fail-closed / anything unexpected -> BLOCK (deny-by-default).
            verdict = ConfinementVerdict.BLOCK

        self._emit(request, verdict, reason=f"cedar:{decision.reason}",
                   untrusted=untrusted, sensitive=sensitive, external=external,
                   matched=decision.matched_policies)
        return verdict

    # -- internals ----------------------------------------------------------------

    @staticmethod
    def _leg(context: dict, key: str) -> bool:
        """Read a boolean risk leg from context, fail-closed (truthy -> True)."""
        return bool(context.get(key, False))

    def _to_request(
        self, request: ActionRequest, untrusted: bool, sensitive: bool, external: bool
    ) -> ActionRequest:
        """Build the Cedar query, carrying the three resolved legs verbatim in context.

        The ``untrusted_input`` leg is REPLACED with the cumulative ``tainted`` value the
        caller supplied — the per-action context's own untrusted flag (if any) does not
        override the session taint. principal/action/resource default to the enforcer's
        fixed scope so the policy set matches on the context legs.
        """
        return ActionRequest(
            request_id=request.request_id or f"c42-{uuid.uuid4().hex}",
            principal=self._principal,
            action=self._action,
            resource=self._resource,
            context={
                "untrusted_input": untrusted,
                "sensitive_access": sensitive,
                "external_state_change": external,
            },
            trace_id=request.trace_id,
        )

    def _emit(
        self,
        request: ActionRequest,
        verdict: ConfinementVerdict,
        *,
        reason: str,
        untrusted: bool,
        sensitive: bool,
        external: bool,
        matched: list[str],
    ) -> None:
        self._audit.append(
            kind="c42_confinement_decision",
            actor="c42_confinement_enforcer",
            payload={
                "request_id": request.request_id,
                "principal": request.principal,
                "action": request.action,
                "resource": request.resource,
                "verdict": verdict.value,
                "reason": reason,
                "legs": {
                    "untrusted_input": untrusted,
                    "sensitive_access": sensitive,
                    "external_state_change": external,
                },
                "matched_policies": matched,
            },
            trace_id=request.trace_id,
        )
