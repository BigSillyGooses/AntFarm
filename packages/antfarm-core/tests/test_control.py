"""C0-core: the additive Phase-1 control-plane contracts."""

from collections.abc import Callable
from typing import Any

from antfarm_core import (
    ActionRequest,
    ConsumptionSample,
    Decision,
    DurableExecutor,
    EmergencyStop,
    GovernorVerdict,
    Limits,
    PolicyDecision,
    PolicyEngine,
    ResourceGovernor,
    StepResult,
    StopReason,
    StopVerdict,
)
from antfarm_core.compartment.catalog import PHASE1_SPECS


def test_decision_and_policy_decision():
    assert {d.value for d in Decision} == {"ALLOW", "DENY", "ESCALATE"}
    allow = PolicyDecision(decision=Decision.ALLOW, reason="permit:p1", matched_policies=["p1"])
    assert allow.allowed is True
    deny = PolicyDecision(decision=Decision.DENY, reason="engine_error", fail_closed=True)
    assert deny.allowed is False and deny.fail_closed is True
    # ESCALATE blocks the effect just like DENY (not allowed).
    esc = PolicyDecision(decision=Decision.ESCALATE, reason="requires_human")
    assert esc.allowed is False


def test_action_request_and_consumption_sample():
    req = ActionRequest(
        request_id="run7-step3-a1",
        principal="Agent::run-7",
        action="Action::http_post",
        resource="Tool::external_api",
        context={"egress": True},
        trace_id="t1",
    )
    assert req.request_id == "run7-step3-a1"
    s = ConsumptionSample(request_id=req.request_id, output_tokens=10, iterations=1)
    assert s.output_tokens == 10


def test_governor_verdict_should_stop():
    cont = GovernorVerdict(verdict=StopVerdict.CONTINUE)
    assert cont.should_stop is False
    stop = GovernorVerdict(
        verdict=StopVerdict.STOP,
        reason=StopReason.LIMIT_BREACH,
        breached_metric="max_wall_clock_s",
        value=12.0,
        limit=10.0,
    )
    assert stop.should_stop is True and stop.reason == StopReason.LIMIT_BREACH


def test_limits_default_unbounded():
    lim = Limits()
    assert lim.max_total_tokens is None and lim.max_wall_clock_s is None
    lim2 = Limits(max_wall_clock_s=2.0, repeat_signature_limit=5, heartbeat_timeout_s=5.0)
    assert lim2.max_wall_clock_s == 2.0


def test_protocols_are_runtime_checkable():
    class _Engine:
        def authorize(self, request: ActionRequest) -> PolicyDecision:
            return PolicyDecision(decision=Decision.DENY, reason="deny-by-default")

    class _Gov:
        def observe(self, sample: ConsumptionSample) -> GovernorVerdict:
            return GovernorVerdict(verdict=StopVerdict.CONTINUE)

    class _Stop:
        def tripped(self) -> bool:
            return False

        def trip(self, reason: str) -> None:
            pass

    class _Durable:
        def submit(self, request: ActionRequest, effect: Callable[[], Any]) -> StepResult:
            return StepResult(request_id=request.request_id, committed=True)

    assert isinstance(_Engine(), PolicyEngine)
    assert isinstance(_Gov(), ResourceGovernor)
    assert isinstance(_Stop(), EmergencyStop)
    assert isinstance(_Durable(), DurableExecutor)


def test_step_result_replay_flag():
    r = StepResult(request_id="x", committed=True, replayed=True, result={"ok": 1})
    assert r.replayed is True and r.committed is True


def test_phase1_specs_present_and_valid():
    assert set(PHASE1_SPECS) == {"C1.1", "C1.2", "C1.3"}
    for spec in PHASE1_SPECS.values():
        assert len(spec.pivot_candidates) >= 2
        assert spec.responsibility and spec.safety_test
