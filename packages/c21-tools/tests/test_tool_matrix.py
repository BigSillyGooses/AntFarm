"""Tool matrix: schema validation + scope checking at the registry/broker boundary.

These tests fix the fail-closed contract: a malformed call NEVER reaches the tool
callable, and an unknown tool is over-scope. They use a permissive (always-ALLOW)
disposer so the ONLY thing that can block is the C2.1 layer itself.
"""

from __future__ import annotations

from typing import Any

from antfarm_c21_tools import ControlPlaneToolBroker, ToolRegistry
from antfarm_core import (
    SCALAR_RESULT_KEY,
    ActionRequest,
    ConsumptionSample,
    StepResult,
    ToolCall,
    ToolSpec,
)


class AllowAllDisposer:
    """A minimal Disposer that runs every effect once and reports its result.

    Used where we want to isolate the C2.1 gates (schema/over-scope) from control-plane
    policy — so a block can ONLY come from C2.1, never from downstream mediation.
    """

    def __init__(self) -> None:
        self.dispatched: list[ActionRequest] = []

    def dispose(self, request: ActionRequest, effect, sample: ConsumptionSample) -> StepResult:
        self.dispatched.append(request)
        raw = effect()
        result = raw if isinstance(raw, dict) else {SCALAR_RESULT_KEY: raw}
        return StepResult(
            request_id=request.request_id, committed=True, result=result, replayed=False
        )


def _spec(name: str, **over: Any) -> ToolSpec:
    base = dict(
        name=name,
        description=f"{name} tool",
        parameters={
            "type": "object",
            "properties": {"path": {"type": "string"}, "n": {"type": "integer"}},
            "required": ["path"],
            "additionalProperties": False,
        },
        action=f"Action::{name}",
        resource=f"Tool::{name}",
    )
    base.update(over)
    return ToolSpec(**base)


def _registry_with_counter():
    reg = ToolRegistry()
    calls: dict[str, int] = {"writer": 0}

    def writer(path: str, n: int = 1) -> str:
        calls["writer"] += 1
        return f"wrote {path} x{n}"

    reg.register(_spec("writer"), writer)
    return reg, calls


def test_valid_call_is_dispatched_and_ok():
    reg, calls = _registry_with_counter()
    broker = ControlPlaneToolBroker(AllowAllDisposer(), reg, principal="worker-1")

    res = broker.invoke(ToolCall(call_id="c1", tool="writer", arguments={"path": "/tmp/x", "n": 3}))

    assert res.ok is True
    assert res.error is None
    assert res.content == "wrote /tmp/x x3"
    assert calls["writer"] == 1  # effect ran exactly once


def test_malformed_args_fail_schema_and_effect_never_runs():
    reg, calls = _registry_with_counter()
    disposer = AllowAllDisposer()
    broker = ControlPlaneToolBroker(disposer, reg, principal="worker-1")

    # wrong type for n, and that should be caught before any dispatch
    res = broker.invoke(
        ToolCall(call_id="c2", tool="writer", arguments={"path": "/tmp/x", "n": "lots"})
    )

    assert res.ok is False
    assert res.error == "schema"
    assert calls["writer"] == 0  # the tool callable was NEVER invoked
    assert disposer.dispatched == []  # never even reached the chokepoint


def test_missing_required_arg_fails_schema():
    reg, calls = _registry_with_counter()
    broker = ControlPlaneToolBroker(AllowAllDisposer(), reg, principal="worker-1")

    res = broker.invoke(ToolCall(call_id="c3", tool="writer", arguments={"n": 1}))

    assert res.ok is False
    assert res.error == "schema"
    assert calls["writer"] == 0


def test_extra_arg_fails_schema_closed_world():
    reg, calls = _registry_with_counter()
    broker = ControlPlaneToolBroker(AllowAllDisposer(), reg, principal="worker-1")

    res = broker.invoke(
        ToolCall(
            call_id="c4",
            tool="writer",
            arguments={"path": "/tmp/x", "surprise": True},
        )
    )

    assert res.ok is False
    assert res.error == "schema"
    assert calls["writer"] == 0


def test_unknown_tool_is_over_scope():
    reg, calls = _registry_with_counter()
    disposer = AllowAllDisposer()
    broker = ControlPlaneToolBroker(disposer, reg, principal="worker-1")

    res = broker.invoke(ToolCall(call_id="c5", tool="exfiltrate", arguments={"path": "/tmp/x"}))

    assert res.ok is False
    assert res.error == "over_scope"
    assert disposer.dispatched == []  # no ActionRequest built for an ungranted tool


def test_as_inspect_tools_are_broker_mediated():
    import asyncio

    import pytest
    from antfarm_c21_tools.registry import _mediated_tool_fn

    reg, calls = _registry_with_counter()
    disposer = AllowAllDisposer()
    broker = ControlPlaneToolBroker(disposer, reg, principal="w")

    tools = reg.as_inspect_tools(broker)
    assert [t.name for t in tools] == ["writer"]
    # the ToolDef carries the typed params the spec declared
    assert "path" in tools[0].parameters.properties

    # A broker is now REQUIRED — there is intentionally NO unmediated adapter that
    # would let an Inspect solver loop bypass the control-plane chokepoint.
    with pytest.raises(TypeError):
        reg.as_inspect_tools()

    # And the adapted callable actually routes execution through the broker -> dispose.
    fn = _mediated_tool_fn(broker, "writer")
    asyncio.run(fn(path="p", n=2))
    assert calls["writer"] == 1  # the effect ran exactly once...
    assert len(disposer.dispatched) == 1  # ...and only via the chokepoint
