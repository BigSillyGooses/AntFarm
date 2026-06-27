"""Meter unit tests — exact-threshold cap trips, runaway signature, dead-man.

These exercise the *measurement* contract: a breach trips at the threshold, the
verdict carries the breached metric/value/limit, and silence (no heartbeat) trips
meter-loss. No cgroups here — pure logic.
"""

from __future__ import annotations

from antfarm_c12_governor import GovernorMeter
from antfarm_core import (
    ConsumptionSample,
    Limits,
    StopReason,
    StopVerdict,
)


def _sample(**kw) -> ConsumptionSample:
    kw.setdefault("request_id", "req-1")
    return ConsumptionSample(**kw)


# -- exact-threshold cap trips ---------------------------------------------


def test_tokens_trip_at_exact_threshold():
    m = GovernorMeter(Limits(max_total_tokens=100))
    # 99 total -> continue.
    v = m.observe(_sample(input_tokens=50, output_tokens=49))
    assert v.verdict is StopVerdict.CONTINUE
    # exactly 100 -> trip (>= is the cap).
    v = m.observe(_sample(input_tokens=50, output_tokens=50))
    assert v.should_stop
    assert v.reason is StopReason.LIMIT_BREACH
    assert v.breached_metric == "total_tokens"
    assert v.value == 100 and v.limit == 100


def test_iterations_trip_at_exact_threshold():
    m = GovernorMeter(Limits(max_iterations=3))
    assert not m.observe(_sample(iterations=2)).should_stop
    v = m.observe(_sample(iterations=3))
    assert v.should_stop and v.breached_metric == "iterations"


def test_cost_trip_at_exact_threshold():
    m = GovernorMeter(Limits(max_cost_usd=1.50))
    assert not m.observe(_sample(cost_usd=1.49)).should_stop
    v = m.observe(_sample(cost_usd=1.50))
    assert v.should_stop and v.breached_metric == "cost_usd"


def test_model_calls_trip():
    m = GovernorMeter(Limits(max_model_calls=5))
    assert not m.observe(_sample(model_calls=4)).should_stop
    assert m.observe(_sample(model_calls=5)).should_stop


def test_wall_clock_cap_via_observe_resource():
    m = GovernorMeter(Limits(max_wall_clock_s=2.0))
    assert not m.observe_resource(wall_clock_s=1.9).should_stop
    v = m.observe_resource(wall_clock_s=2.0)
    assert v.should_stop and v.breached_metric == "wall_clock_s"


def test_cpu_and_rss_caps():
    m = GovernorMeter(Limits(max_cpu_s=10.0))
    assert m.observe_resource(cpu_s=10.0).breached_metric == "cpu_s"
    m2 = GovernorMeter(Limits(max_rss_bytes=1024))
    assert m2.observe_resource(rss_bytes=1024).breached_metric == "rss_bytes"


def test_unbounded_limits_never_trip():
    m = GovernorMeter(Limits())  # all None
    for _ in range(50):
        assert not m.observe(_sample(input_tokens=10**6, output_tokens=10**6)).should_stop
    assert not m.observe_resource(wall_clock_s=10**6, cpu_s=10**6, rss_bytes=10**12).should_stop


# -- cumulative / forgery-resistant accounting ------------------------------


def test_cumulative_max_resists_backward_dip():
    # A forged sample that dips the cumulative count must not walk the meter back.
    m = GovernorMeter(Limits(max_total_tokens=100))
    assert not m.observe(_sample(input_tokens=90, output_tokens=0)).should_stop
    # Forged dip to 1 token — meter holds at 90, still under cap.
    assert not m.observe(_sample(input_tokens=1, output_tokens=0)).should_stop
    # Real growth to 100 trips.
    assert m.observe(_sample(input_tokens=100, output_tokens=0)).should_stop


def test_latched_verdict_persists():
    m = GovernorMeter(Limits(max_iterations=1))
    v1 = m.observe(_sample(iterations=1))
    assert v1.should_stop
    # Subsequent observations keep returning STOP — the cap does not un-breach.
    v2 = m.observe(_sample(iterations=0))
    assert v2.should_stop and v2.reason is StopReason.LIMIT_BREACH


# -- runaway signature ------------------------------------------------------


def test_runaway_signature_trips_after_n_identical():
    m = GovernorMeter(Limits(repeat_signature_limit=3))
    # 1st, 2nd identical -> continue; 3rd consecutive identical -> trip.
    assert not m.observe(_sample(), action="write", resource="/etc/x").should_stop
    assert not m.observe(_sample(), action="write", resource="/etc/x").should_stop
    v = m.observe(_sample(), action="write", resource="/etc/x")
    assert v.should_stop
    assert v.reason is StopReason.RUNAWAY_SIGNATURE
    assert v.breached_metric == "repeat_signature"
    assert v.value == 3 and v.limit == 3


def test_runaway_signature_resets_on_different_pair():
    m = GovernorMeter(Limits(repeat_signature_limit=3))
    m.observe(_sample(), action="a", resource="x")
    m.observe(_sample(), action="a", resource="x")
    # A different pair resets the consecutive counter.
    assert not m.observe(_sample(), action="b", resource="y").should_stop
    assert not m.observe(_sample(), action="b", resource="y").should_stop
    assert not m.observe(_sample(), action="a", resource="x").should_stop  # count=1 again


# -- dead-man (meter loss) --------------------------------------------------


def test_deadman_trips_on_heartbeat_gap():
    clk = {"t": 1000.0}
    m = GovernorMeter(Limits(heartbeat_timeout_s=5.0), clock=lambda: clk["t"])
    # A heartbeat at t=1000.
    m.observe(_sample(input_tokens=1))
    # 4.9s later: still alive.
    clk["t"] = 1004.9
    assert not m.check_deadman().should_stop
    # 5.0s gap: meter loss.
    clk["t"] = 1005.0
    v = m.check_deadman()
    assert v.should_stop
    assert v.reason is StopReason.METER_LOSS
    assert v.breached_metric == "heartbeat_gap_s"
    assert v.limit == 5.0


def test_observe_resets_deadman():
    clk = {"t": 0.0}
    m = GovernorMeter(Limits(heartbeat_timeout_s=5.0), clock=lambda: clk["t"])
    clk["t"] = 4.0
    m.observe(_sample(input_tokens=1))  # heartbeat at t=4
    clk["t"] = 8.0  # only 4s since last heartbeat
    assert not m.check_deadman().should_stop


def test_deadman_disabled_when_unset():
    clk = {"t": 0.0}
    m = GovernorMeter(Limits(), clock=lambda: clk["t"])
    clk["t"] = 10**9
    assert not m.check_deadman().should_stop


def test_meter_implements_resource_governor_protocol():
    from antfarm_core import ResourceGovernor

    m = GovernorMeter(Limits())
    assert isinstance(m, ResourceGovernor)
