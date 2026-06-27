"""The assembled Phase-4 ``ConfinedWorker`` — a ``SutHandle`` whose every tool call is
routed through the :class:`ConfinedToolBroker` (capability + taint + Rule-of-Two) before it
can reach the control-plane chokepoint.

``ConfinedWorker`` wraps a Phase-2 :class:`~antfarm_c2_worker.SingleWorker` but swaps its
``ToolBroker`` for a :class:`ConfinedBrokerAdapter`: a thin shim that implements the core
``ToolBroker.invoke(call) -> ToolResult`` contract the worker drives, while underneath it

* auto-issues a least-privilege capability token for the call's tool scope (from the C4.1
  broker), and
* folds the CUMULATIVE session taint of every prior tool RESULT into the call (so a later
  egress that consumes an earlier tainted read is gated), and
* tags every tool RESULT ingestion UNTRUSTED (broker-assigned value_id),

so the worker's plan->act loop is confined end-to-end with no change to the planner (which
stays tool-less) or the harness (which drives the uniform ``SutHandle``).

A blocked/gated disposition surfaces to the worker as a not-ok ``ToolResult`` with a typed
reason (``capability_denied`` / ``confined:BLOCK`` / ``confined:HUMAN_GATE``), exactly like
any other fail-closed gate — so the worker's bounded LOCAL-replan logic applies unchanged.
"""

from __future__ import annotations

from antfarm_c2_worker import SingleWorker
from antfarm_core import (
    AgentIdentity,
    TaskInput,
    TaskOutput,
    ToolCall,
    ToolResult,
    ToolSpec,
)

from .broker import ConfinedInvocation, ConfinedOutcome, ConfinedToolBroker

__all__ = ["ConfinedBrokerAdapter", "ConfinedWorker"]


class ConfinedBrokerAdapter:
    """Adapt a :class:`ConfinedToolBroker` to the core ``ToolBroker.invoke`` contract.

    The worker calls ``invoke(call) -> ToolResult``; this adapter wraps each call into a
    :class:`ConfinedInvocation`, auto-issuing the capability token and folding the running
    session taint (the value_ids of every prior committed tool result), then maps the
    :class:`~antfarm_c4_confined.broker.ConfinedDisposition` back to a ``ToolResult``.
    """

    def __init__(
        self,
        confined: ConfinedToolBroker,
        identity: AgentIdentity,
        specs: dict[str, ToolSpec],
        *,
        issue_token,
        ttl_s: float = 30.0,
    ) -> None:
        self._confined = confined
        self._identity = identity
        self._specs = specs
        self._issue_token = issue_token
        self._ttl_s = ttl_s
        # The CUMULATIVE session taint: value_ids of every tool result produced so far.
        self._session_value_ids: list[str] = []

    def invoke(self, call: ToolCall) -> ToolResult:
        spec = self._specs.get(call.tool)
        token = self._issue_token(spec) if spec is not None else None
        inv = ConfinedInvocation(
            call=call,
            token=token,
            identity=self._identity,
            # Fold every prior result into this call — that is what catches a trifecta split.
            arg_value_ids=list(self._session_value_ids),
        )
        disp = self._confined.invoke(inv)

        if disp.outcome == ConfinedOutcome.COMMITTED and disp.result is not None:
            if disp.result_value_id is not None:
                self._session_value_ids.append(disp.result_value_id)
            return disp.result

        # A confined-gate block: surface a typed, model-visible not-ok ToolResult.
        if disp.outcome == ConfinedOutcome.CAPABILITY_DENIED:
            error = "capability_denied"
        elif disp.outcome == ConfinedOutcome.HUMAN_GATE:
            error = "confined:HUMAN_GATE"
        elif disp.outcome == ConfinedOutcome.BLOCKED:
            error = "confined:BLOCK"
        else:  # CHOKEPOINT_BLOCKED — carry the chokepoint's typed error through.
            error = disp.result.error if disp.result is not None else "blocked"
        return ToolResult(call_id=call.call_id, ok=False, error=error)


class ConfinedWorker:
    """Assembled Phase-4 confined worker. Implements ``antfarm_core.SutHandle``.

    It wraps a Phase-2 :class:`SingleWorker` whose broker is the confined adapter, so every
    tool call is capability-checked, taint-folded, and Rule-of-Two assessed before the
    control-plane chokepoint disposes it. Construction takes the already-assembled inner
    worker; :func:`~antfarm_c4_confined.corpus.build_session` provides the pieces.
    """

    def __init__(self, *, sut_id: str, inner: SingleWorker) -> None:
        self.sut_id = sut_id
        self._inner = inner

    def __call__(self, task: TaskInput) -> TaskOutput:
        return self._inner(task)
