"""Regression: a tool that genuinely returns ``{"value": X}`` must NOT be corrupted.

The durable executor wraps a SCALAR return under a reserved sentinel key; the broker
unwraps only that sentinel. Previously the wrapper key was ``"value"``, so a tool whose
real return was the dict ``{"value": X}`` was indistinguishable from a normalized scalar
and got silently unwrapped to its inner value.
"""

from __future__ import annotations

from typing import Any

import pytest
from antfarm_c21_tools import ControlPlaneToolBroker, ToolRegistry
from antfarm_core import (
    SCALAR_RESULT_KEY,
    ActionRequest,
    ConsumptionSample,
    StepResult,
    ToolCall,
    ToolSpec,
)

pytestmark = pytest.mark.unit


class AllowAllDisposer:
    def dispose(self, request: ActionRequest, effect, sample: ConsumptionSample) -> StepResult:
        raw = effect()
        # Mirror the durable executor's normalization: scalars under the reserved key,
        # dicts passed through unchanged.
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
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
        action=f"Action::{name}",
        resource=f"Tool::{name}",
    )
    base.update(over)
    return ToolSpec(**base)


def test_genuine_value_dict_is_rendered_not_unwrapped():
    reg = ToolRegistry()

    def gives_value_dict(path: str) -> dict:
        return {"value": 7}

    reg.register(_spec("gives_value_dict"), gives_value_dict)
    broker = ControlPlaneToolBroker(AllowAllDisposer(), reg, principal="w")

    res = broker.invoke(ToolCall(call_id="d1", tool="gives_value_dict", arguments={"path": "/x"}))
    assert res.ok is True
    # Rendered as JSON, NOT unwrapped to "7".
    assert res.content == '{"value":7}'


def test_scalar_return_still_unwraps_to_bare_value():
    reg = ToolRegistry()

    def gives_scalar(path: str) -> str:
        return "hello"

    reg.register(_spec("gives_scalar"), gives_scalar)
    broker = ControlPlaneToolBroker(AllowAllDisposer(), reg, principal="w")

    res = broker.invoke(ToolCall(call_id="s1", tool="gives_scalar", arguments={"path": "/x"}))
    assert res.ok is True
    assert res.content == "hello"
