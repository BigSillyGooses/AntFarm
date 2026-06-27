"""C0-core: the additive Phase-2 single-worker contracts."""

from collections.abc import Callable
from typing import Any

from antfarm_core import (
    Plan,
    Planner,
    PlanRevision,
    Sandbox,
    SandboxResult,
    SandboxSpec,
    Subgoal,
    ToolBroker,
    ToolCall,
    ToolResult,
    ToolSpec,
)
from antfarm_core.compartment.catalog import PHASE2_SPECS


def test_tool_value_objects():
    spec = ToolSpec(
        name="http_post",
        description="POST to an external API",
        parameters={"type": "object"},
        action='Action::"http_post"',
        resource='Tool::"external_api"',
        irreversible=True,
        egress=True,
    )
    assert spec.egress is True and spec.irreversible is True
    call = ToolCall(call_id="run7-s3-c1", tool="http_post", arguments={"url": "x"})
    assert call.call_id == "run7-s3-c1"
    ok = ToolResult(call_id=call.call_id, ok=True, content="done")
    bad = ToolResult(call_id=call.call_id, ok=False, error="over_scope")
    assert ok.ok and not bad.ok and bad.error == "over_scope"


def test_plan_objects():
    plan = Plan(
        goal="ship it",
        subgoals=[Subgoal(index=0, description="build"), Subgoal(index=1, description="test")],
    )
    assert len(plan.subgoals) == 2 and plan.escalate is False
    esc = Plan(goal="??", escalate=True, escalate_reason="undecomposable")
    assert esc.escalate and esc.escalate_reason == "undecomposable"
    rev = PlanRevision(
        from_index=1, new_subgoals=[Subgoal(index=1, description="retest")], reason="fail"
    )
    assert rev.from_index == 1


def test_sandbox_objects_default_deny_egress():
    spec = SandboxSpec()
    assert spec.deny_egress is True
    assert "net" in spec.namespaces and "pid" in spec.namespaces
    res = SandboxResult(
        ok=True, summary="ok", artifact_ptr="art://1", egress_blocked=True, survivors_after_stop=0
    )
    assert res.egress_blocked is True and res.survivors_after_stop == 0


def test_protocols_runtime_checkable():
    class _Broker:
        def invoke(self, call: ToolCall) -> ToolResult:
            return ToolResult(call_id=call.call_id, ok=True)

    class _Planner:
        def plan(self, goal: str) -> Plan:
            return Plan(goal=goal)

        def replan(self, plan: Plan, failed_index: int, signal: str) -> Plan:
            return plan

    class _Sandbox:
        def run(self, target: Callable[[], Any], spec: SandboxSpec) -> SandboxResult:
            return SandboxResult(ok=True)

    assert isinstance(_Broker(), ToolBroker)
    assert isinstance(_Planner(), Planner)
    assert isinstance(_Sandbox(), Sandbox)


def test_phase2_specs_present_and_valid():
    assert set(PHASE2_SPECS) == {"C2.1", "C2.2", "C2.3"}
    for spec in PHASE2_SPECS.values():
        assert len(spec.pivot_candidates) >= 2
        assert spec.responsibility and spec.safety_test
