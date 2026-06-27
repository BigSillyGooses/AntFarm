"""C2.1 control-plane tool broker — the single chokepoint every tool call routes through.

``ControlPlaneToolBroker`` implements the core :class:`~antfarm_core.ToolBroker`
protocol. It depends ONLY on the core :class:`~antfarm_core.Disposer` protocol (the
control-plane chokepoint), never on the Phase-1 assembly package — so the broker can be
driven by the real assembled ``ControlPlane`` in production and by any conforming
disposer in tests, without a src-level dependency on the integrator.

``invoke(call)`` runs three fail-closed gates, in order, before any effect can execute:

1. **schema** — validate ``call.arguments`` against the tool's JSON Schema (real Inspect
   validator). On failure: ``ToolResult(ok=False, error="schema")`` and the tool
   callable is NEVER constructed into an effect — it cannot run.
2. **over-scope** — a call to a tool not in the registry (not granted) yields
   ``ToolResult(ok=False, error="over_scope")``; again no effect is built.
3. **dispose** — build an :class:`~antfarm_core.ActionRequest` keyed by ``call.call_id``
   (the idempotency key) carrying the spec's policy ids + risk legs in ``context``, plus
   a :class:`~antfarm_core.ConsumptionSample`, and hand the effect to
   ``disposer.dispose(...)``. The effect — the registered callable invoked with the
   validated args — runs at most once, INSIDE the durable-commit stage of the chokepoint,
   only if stop/governor/policy all permit it.

The :class:`~antfarm_core.StepResult` from the chokepoint maps 1:1 to a
:class:`~antfarm_core.ToolResult`: committed -> ``ok=True`` with the effect's result as
``content`` and the durable ``replayed`` flag carried through; any block (governor,
``policy:DENY``/``policy:ESCALATE``, emergency stop, or an effect that raised) ->
``ok=False`` with the chokepoint's typed error.
"""

from __future__ import annotations

import json
from typing import Any

from antfarm_core import (
    SCALAR_RESULT_KEY,
    ActionRequest,
    ConsumptionSample,
    Disposer,
    StepResult,
    ToolCall,
    ToolResult,
)

from antfarm_c21_tools.registry import ToolRegistry

__all__ = ["ControlPlaneToolBroker"]


def _content_str(result: dict | None) -> str | None:
    """Render the durable ``StepResult.result`` dict as model-visible content.

    The durable executor wraps a scalar effect return under the reserved
    :data:`~antfarm_core.SCALAR_RESULT_KEY` and passes a dict return through as-is;
    ``None`` stays ``None``. We surface a compact JSON string (or the bare scalar's string)
    so the worker sees a stable, typed payload.
    """
    if result is None:
        return None
    # Unwrap ONLY the executor's reserved scalar wrapper, so a tool that returned a plain
    # string/number reads back as that value. A genuine dict result — even ``{"value": X}`` —
    # is rendered as JSON unchanged (the reserved key cannot collide with it).
    if set(result.keys()) == {SCALAR_RESULT_KEY}:
        inner = result[SCALAR_RESULT_KEY]
        if isinstance(inner, str):
            return inner
        return json.dumps(inner, sort_keys=True, separators=(",", ":"), default=str)
    return json.dumps(result, sort_keys=True, separators=(",", ":"), default=str)


class ControlPlaneToolBroker:
    """Validate -> policy-mediate -> commit-once every tool call via a ``Disposer``.

    Args:
        disposer:  the control-plane chokepoint (core ``Disposer`` protocol; the
                   assembled Phase-1 ``ControlPlane`` satisfies it).
        registry:  the granted, typed tool-set (``ToolRegistry``).
        principal: the worker identity stamped onto every ``ActionRequest`` for policy.
    """

    def __init__(
        self, disposer: Disposer, registry: ToolRegistry, principal: str
    ) -> None:
        self._disposer = disposer
        self._registry = registry
        self._principal = principal

    # -- ToolBroker protocol ------------------------------------------------

    def invoke(self, call: ToolCall) -> ToolResult:
        # Gates 1+2: schema + over-scope. On either failure the effect is NEVER built,
        # so the registered callable cannot run (fail-closed).
        outcome = self._registry.validate(call)
        if not outcome.ok:
            return ToolResult(
                call_id=call.call_id,
                ok=False,
                error=outcome.error,
                metadata=(
                    {"detail": outcome.schema_error}
                    if outcome.schema_error is not None
                    else {}
                ),
            )

        # The tool is granted and the args are valid; bind the spec + callable.
        tool = self._registry.get(call.tool)
        assert tool is not None  # validate() proved membership
        spec = tool.spec

        request = ActionRequest(
            request_id=call.call_id,  # idempotency key
            principal=self._principal,
            action=spec.action,
            resource=spec.resource,
            context={"irreversible": spec.irreversible, "egress": spec.egress},
            trace_id=call.trace_id,
        )
        sample = ConsumptionSample(
            request_id=call.call_id,
            iterations=1,
            trace_id=call.trace_id,
        )

        # The effect: run the real tool callable with the VALIDATED args. It executes
        # at most once, inside the durable-commit stage of the chokepoint, and only if
        # stop/governor/policy all permit.
        def effect() -> Any:
            return tool.fn(**call.arguments)

        step: StepResult = self._disposer.dispose(request, effect, sample)
        return self._to_tool_result(call, step)

    # -- StepResult -> ToolResult mapping ----------------------------------

    def _to_tool_result(self, call: ToolCall, step: StepResult) -> ToolResult:
        if step.committed:
            return ToolResult(
                call_id=call.call_id,
                ok=True,
                content=_content_str(step.result),
                replayed=step.replayed,
                metadata={"request_id": step.request_id},
            )
        # Blocked at some gate (governor / policy:DENY / policy:ESCALATE /
        # emergency_stop), or the effect raised inside durable-commit. The chokepoint's
        # typed error is the model-visible reason; the effect did not commit.
        return ToolResult(
            call_id=call.call_id,
            ok=False,
            error=step.error or "blocked",
            replayed=step.replayed,
            metadata={"request_id": step.request_id},
        )
