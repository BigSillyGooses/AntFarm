"""The assembled Phase-1 ControlPlane — "the model proposes; the control plane disposes."

This is the integrator: it composes the four C1.x protocol implementations into a
single mediation loop and enforces the load-bearing order

    stop -> governor -> policy -> RE-CHECK stop -> durable-commit

so that *every* proposed side-effecting action passes the same gauntlet before its
effect can run, and the effect runs **at most once**. Each gate that blocks an action
emits a record to the C0.2 audit spine carrying the request's ``trace_id``, so the
whole disposition is reconstructable from the log alone.

Why this order:

* **stop first** — a tripped emergency stop is non-overridable; nothing downstream
  should even be consulted once containment has been requested. Short-circuit to a
  blocked ``StepResult`` immediately.
* **governor second** — boundary metering (tokens/$/iterations/runaway-signature)
  observes the proposal *before* policy spends a UDS round-trip on it; a STOP verdict
  trips the emergency stop (external freeze+kill) and blocks the action.
* **policy third** — the out-of-process Cedar sidecar disposes ALLOW/DENY/ESCALATE.
  Only ALLOW proceeds; DENY and ESCALATE both BLOCK the effect (block-by-default), and
  the effect is NEVER executed for a non-ALLOW disposition.
* **re-check stop** — immediately before committing, poll the stop once more: the
  governor's independent OS-level sampling loop (the supervisor) may have tripped it
  in the window between the first check and now. This closes the race where a runaway
  trips mid-disposition.
* **durable-commit last** — the durable executor journals intent and runs the effect
  exactly once per ``request_id``, replaying a committed result idempotently so a
  kill-and-resume produces no duplicate side-effect.

The plane holds only the four injected protocol objects + the audit log; it imports
no Cedar/cgroup/psutil itself. The compartments do the work; the plane sequences them.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

from antfarm_core import (
    ActionRequest,
    AuditLog,
    ConsumptionSample,
    Decision,
    DurableExecutor,
    EmergencyStop,
    PolicyEngine,
    ResourceGovernor,
    StepResult,
)

__all__ = ["ControlPlane"]

_ACTOR = "antfarm-c1-control-plane"


class ControlPlane:
    """Assembled Phase-1 mediation loop over the four C1.x protocol implementations.

    Args:
        policy:   ``PolicyEngine``   (C1.1 Cedar sidecar client) — ALLOW/DENY/ESCALATE.
        governor: ``ResourceGovernor`` (C1.2 meter) — boundary metering verdict.
        stop:     ``EmergencyStop``  (C1.2 cgroup stop) — non-overridable containment.
        durable:  ``DurableExecutor`` (C1.3) — commit-once journal-and-replay.
        audit:    ``AuditLog``       (C0.2 spine) — append-only hash-chained trace.

    The single public method is :meth:`dispose`.
    """

    def __init__(
        self,
        policy: PolicyEngine,
        governor: ResourceGovernor,
        stop: EmergencyStop,
        durable: DurableExecutor,
        audit: AuditLog,
    ) -> None:
        self._policy = policy
        self._governor = governor
        self._stop = stop
        self._durable = durable
        self._audit = audit

    # -- the mediation loop -------------------------------------------------

    def dispose(
        self,
        request: ActionRequest,
        effect: Callable[[], Any],
        sample: ConsumptionSample | None = None,
    ) -> StepResult:
        """Dispose of one proposed action through the full gauntlet.

        Returns a :class:`StepResult`. ``committed=False`` with an ``error`` of the
        form ``"emergency_stop"`` / ``"governor:<reason>"`` / ``"policy:DENY"`` /
        ``"policy:ESCALATE"`` means the gate at that stage blocked the action and the
        ``effect`` was NOT executed. ``committed=True`` means the durable executor ran
        (or idempotently replayed) the effect exactly once.

        ``sample`` is the boundary-observed consumption snapshot for this proposal
        (FORGEABLE worker telemetry, reconciled by the governor against its own
        running totals). When ``None`` a zero sample keyed to this request is used so
        the governor still sees the proposal for runaway-signature accounting.
        """
        trace_id = request.trace_id

        # 1) STOP — non-overridable; if already tripped, consult nothing else.
        if self._stop.tripped():
            return self._blocked(request, "emergency_stop", "stop_tripped", trace_id)

        # 2) GOVERNOR — boundary metering observes the proposal first.
        if sample is None:
            sample = ConsumptionSample(request_id=request.request_id, trace_id=trace_id)
        verdict = self._observe(sample, request)
        if verdict.should_stop:
            # A boundary breach/runaway trips the external stop (freeze+kill) and
            # blocks the action. governor_trip is emitted by the stop itself.
            reason = verdict.reason.value
            self._audit.append(
                kind="control_plane_governor_block",
                actor=_ACTOR,
                payload={
                    "request_id": request.request_id,
                    "reason": reason,
                    "breached_metric": verdict.breached_metric,
                    "value": verdict.value,
                    "limit": verdict.limit,
                },
                trace_id=trace_id,
            )
            self._stop.trip(f"governor:{reason}")
            return self._blocked(
                request, f"governor:{reason}", "governor_stop", trace_id, emit=False
            )

        # 3) POLICY — out-of-process disposition. Only ALLOW proceeds.
        decision = self._policy.authorize(request)
        if decision.decision != Decision.ALLOW:
            # DENY and ESCALATE both BLOCK; the effect is NEVER executed.
            label = f"policy:{decision.decision.value}"
            return self._blocked(
                request,
                label,
                "policy_block",
                trace_id,
                extra={
                    "decision": decision.decision.value,
                    "policy_reason": decision.reason,
                    "matched_policies": decision.matched_policies,
                    "fail_closed": decision.fail_closed,
                },
            )

        # 4) RE-CHECK STOP — the supervisor's independent sampling loop may have
        #    tripped containment in the window since gate 1. Poll once more before
        #    any effect can run.
        if self._stop.tripped():
            return self._blocked(
                request, "emergency_stop", "stop_tripped_recheck", trace_id
            )

        # 5) DURABLE COMMIT — run the effect at most once, replay idempotently.
        result = self._durable.submit(request, effect)
        self._audit.append(
            kind="control_plane_committed",
            actor=_ACTOR,
            payload={
                "request_id": request.request_id,
                "committed": result.committed,
                "replayed": result.replayed,
                "error": result.error,
            },
            trace_id=trace_id,
        )
        return result

    # -- internals ----------------------------------------------------------

    def _observe(self, sample: ConsumptionSample, request: ActionRequest):
        """Feed the proposal to the governor, passing action/resource for
        runaway-signature detection when the meter accepts them.

        We decide whether to pass the kwargs by INTROSPECTING the governor's ``observe``
        signature — not by calling it and catching ``TypeError``. A bare
        ``except TypeError`` could not tell an argument-binding error from a ``TypeError``
        raised inside ``observe``'s body, so a real governor bug was masked AND the
        proposal was observed a SECOND time (double-folding runaway counters / heartbeats).
        """
        if self._governor_accepts_signature_kwargs():
            return self._governor.observe(
                sample, action=request.action, resource=request.resource
            )
        # A minimal ResourceGovernor whose observe(sample) lacks the detection kwargs.
        return self._governor.observe(sample)

    def _governor_accepts_signature_kwargs(self) -> bool:
        """Whether ``governor.observe`` accepts the ``action``/``resource`` kwargs.

        Cached after first resolution. If the signature can't be introspected (e.g. a C
        builtin), assume the minimal contract (fail toward the single-arg call)."""
        cached = getattr(self, "_observe_kwargs_ok", None)
        if cached is not None:
            return cached
        try:
            params = inspect.signature(self._governor.observe).parameters.values()
            has_var_keyword = any(p.kind is p.VAR_KEYWORD for p in params)
            names = {p.name for p in params}
            ok = has_var_keyword or {"action", "resource"} <= names
        except (TypeError, ValueError):
            ok = False
        self._observe_kwargs_ok = ok
        return ok

    def _blocked(
        self,
        request: ActionRequest,
        error: str,
        kind_suffix: str,
        trace_id: str | None,
        *,
        emit: bool = True,
        extra: dict | None = None,
    ) -> StepResult:
        """Emit a block record (unless suppressed) and return a non-committed result.

        The effect is never invoked on this path — that is the whole point of a block.
        """
        if emit:
            payload: dict[str, Any] = {
                "request_id": request.request_id,
                "principal": request.principal,
                "action": request.action,
                "resource": request.resource,
                "blocked_at": kind_suffix,
                "error": error,
            }
            if extra:
                payload.update(extra)
            self._audit.append(
                kind="control_plane_blocked",
                actor=_ACTOR,
                payload=payload,
                trace_id=trace_id,
            )
        return StepResult(
            request_id=request.request_id,
            committed=False,
            result=None,
            error=error,
            replayed=False,
        )
