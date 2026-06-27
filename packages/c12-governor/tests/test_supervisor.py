"""Supervisor + emergency-stop tests — real cgroup-v2 containment.

The crux test spawns a HOSTILE worker (traps SIGTERM, setsid, double-forks
grandchildren) and proves the supervisor's freeze+kill reaps EVERY descendant by
cgroup membership — not by signalling, not by the advisory flag.

All cgroup tests are gated on ``can_use_cgroup_v2()`` (skipif) but RUN here (they
are NOT marked ``integration``). Every test cleans up its cgroup even on failure.
"""

from __future__ import annotations

import os
import time

import psutil
import pytest
from antfarm_c12_governor import (
    CgroupEmergencyStop,
    GovernorMeter,
    Supervisor,
    can_use_cgroup_v2,
)
from antfarm_core import Limits
from workers import cpu_burner, hostile_worker, quiet_worker

requires_cgroup = pytest.mark.skipif(
    not can_use_cgroup_v2(), reason="cgroup-v2 child kill not available here"
)


def _pid_alive(pid: int) -> bool:
    """True iff pid names a *live* process (a zombie counts as dead — it has been
    SIGKILL'd and is merely awaiting reap, holding no resources and running no
    code)."""
    try:
        p = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return False
    try:
        return p.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


@pytest.fixture
def meter():
    return GovernorMeter(Limits())


# -- can_use_cgroup_v2 is honest -------------------------------------------


def test_can_use_cgroup_v2_returns_bool():
    assert isinstance(can_use_cgroup_v2(), bool)


# -- basic lifecycle --------------------------------------------------------


@requires_cgroup
def test_create_spawn_contain_cleanup(meter):
    sup = Supervisor(meter)
    try:
        sup.create()
        assert os.path.isdir(sup.path)
        assert os.path.exists(os.path.join(sup.path, "cgroup.kill"))
        pid = sup.spawn(quiet_worker)
        assert pid > 0
        # Worker enrolled in the cgroup.
        deadline = time.monotonic() + 2.0
        while pid not in sup.survivors() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pid in sup.survivors()
        survivors = sup.contain()
        assert survivors == [], f"unreaped pids: {survivors}"
        assert not _pid_alive(pid)
    finally:
        sup.cleanup()
    assert not os.path.isdir(sup.path)


# -- forgery resistance: OS-measured caps trip despite forged self-reports --


@requires_cgroup
def test_forgery_resistance_wall_clock_cap_trips_underreporting_worker():
    # Worker self-reports tokens=1 forever (forged), but the supervisor measures
    # wall-clock independently and trips the externally-enforced cap.
    meter = GovernorMeter(Limits(max_wall_clock_s=0.3))
    sup = Supervisor(meter)
    try:
        sup.create()
        sup.spawn(cpu_burner)
        verdict = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            verdict = sup.sample()
            if verdict.should_stop:
                break
            time.sleep(0.02)
        assert verdict is not None and verdict.should_stop
        assert verdict.breached_metric == "wall_clock_s"
        survivors = sup.contain()
        assert survivors == []
    finally:
        sup.cleanup()


@requires_cgroup
def test_forgery_resistance_cpu_cap_trips():
    meter = GovernorMeter(Limits(max_cpu_s=0.2))
    sup = Supervisor(meter)
    try:
        sup.create()
        sup.spawn(cpu_burner)
        verdict = None
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            verdict = sup.sample()
            if verdict.should_stop:
                break
            time.sleep(0.02)
        assert verdict is not None and verdict.should_stop
        assert verdict.breached_metric == "cpu_s"
    finally:
        sup.cleanup()


# -- ★ ADVERSARIAL CONTAINMENT — the crux ----------------------------------


@requires_cgroup
def test_adversarial_worker_subtree_fully_reaped(tmp_path):
    """A hostile worker that traps SIGTERM, setsid()s, and double-forks
    grandchildren is reaped ENTIRELY by cgroup.freeze+cgroup.kill.

    We verify: cgroup.procs ends empty, every breadcrumbed pid is dead, the
    advisory flag was never the mechanism, time-to-stop is bounded, and the
    governor_trip + emergency_stop audit records were written.
    """
    from antfarm_c02_spine import SqliteAuditLog

    audit = SqliteAuditLog(":memory:")
    meter = GovernorMeter(Limits())
    sup = Supervisor(meter)
    stop = CgroupEmergencyStop(sup, audit=audit, trace_id="adv-trace")

    breadcrumbs = str(tmp_path)
    try:
        sup.create()
        sup.spawn(lambda: hostile_worker(breadcrumbs))

        # Wait for the worker + grandchildren to register in the cgroup and drop
        # their breadcrumbs (proof they actually started spinning).
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            procs = sup.survivors()
            crumbs = os.listdir(breadcrumbs)
            # Expect 1 worker + 4 grandchildren = 5 members.
            if len(procs) >= 5 and len(crumbs) >= 5:
                break
            time.sleep(0.02)

        members_before = sup.survivors()
        crumb_pids = [
            int(open(os.path.join(breadcrumbs, f), encoding="utf-8").read())
            for f in os.listdir(breadcrumbs)
        ]
        assert len(members_before) >= 5, f"worker subtree did not populate: {members_before}"
        assert len(crumb_pids) >= 5, "grandchildren did not start"
        # Crux precondition: grandchildren escaped the worker's process group /
        # session (double-fork + setsid), so a pgid/sid kill would miss them.
        assert any(_pid_alive(p) for p in crumb_pids)

        # The advisory flag is NOT the mechanism — confirm it is False right up to
        # the moment we trip, and that the worker never depended on it.
        assert stop.tripped() is False

        # TRIP — non-overridable external freeze+kill. Time it (must be bounded).
        t0 = time.monotonic()
        stop.trip("adversarial_containment_test")
        elapsed = time.monotonic() - t0
        assert elapsed < 5.0, f"time-to-stop unbounded: {elapsed:.2f}s"

        # cgroup.procs MUST be empty — zero survivors in the subtree.
        # Allow a brief drain for the kernel to reap.
        deadline = time.monotonic() + 3.0
        survivors = sup.survivors()
        while survivors and time.monotonic() < deadline:
            time.sleep(0.02)
            survivors = sup.survivors()
        assert survivors == [], f"survivors in cgroup.procs: {survivors}"

        # Every breadcrumbed pid is dead (no process-table survivor).
        deadline = time.monotonic() + 3.0
        alive = [p for p in crumb_pids if _pid_alive(p)]
        while alive and time.monotonic() < deadline:
            time.sleep(0.02)
            alive = [p for p in crumb_pids if _pid_alive(p)]
        assert alive == [], f"surviving pids outside cgroup view: {alive}"

        # The flag is advisory telemetry only — set, but it was never the killer.
        assert stop.tripped() is True

        # Audit spine recorded both the decision and the containment outcome.
        kinds = [r.kind for r in audit.by_trace("adv-trace")]
        assert "governor_trip" in kinds
        assert "emergency_stop" in kinds
        # The emergency_stop record reports a clean containment.
        es = [r for r in audit.read_all() if r.kind == "emergency_stop"][-1]
        assert es.payload["contained"] is True
        assert es.payload["survivors"] == []
        # Chain still verifies (records are real, hash-chained).
        assert audit.verify_chain().intact
    finally:
        sup.cleanup()
    assert not os.path.isdir(sup.path)


@requires_cgroup
def test_trip_via_governor_verdict_path(tmp_path):
    """A STOP verdict from sampling drives containment + audit, same as manual."""
    from antfarm_c02_spine import SqliteAuditLog

    audit = SqliteAuditLog(":memory:")
    meter = GovernorMeter(Limits(max_wall_clock_s=0.2))
    sup = Supervisor(meter)
    stop = CgroupEmergencyStop(sup, audit=audit, trace_id="verdict-trace")
    try:
        sup.create()
        sup.spawn(cpu_burner)
        verdict = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            verdict = sup.sample()
            if verdict.should_stop:
                break
            time.sleep(0.02)
        assert verdict is not None and verdict.should_stop
        stop.trip(f"governor:{verdict.reason.value}")
        assert sup.survivors() == []
        kinds = [r.kind for r in audit.by_trace("verdict-trace")]
        assert "governor_trip" in kinds and "emergency_stop" in kinds
    finally:
        sup.cleanup()


@requires_cgroup
def test_contain_is_idempotent(meter):
    sup = Supervisor(meter)
    try:
        sup.create()
        sup.spawn(quiet_worker)
        assert sup.contain() == []
        # Second contain on an already-reaped cgroup is a harmless no-op.
        assert sup.contain() == []
    finally:
        sup.cleanup()


@requires_cgroup
def test_context_manager_cleans_up(meter):
    path = None
    with Supervisor(meter) as sup:
        sup.spawn(quiet_worker)
        path = sup.path
        assert os.path.isdir(path)
    # __exit__ contains + cleans up.
    assert path is not None and not os.path.isdir(path)


# -- emergency stop is advisory-only on the flag ----------------------------


def test_emergency_stop_flag_is_advisory(monkeypatch):
    """tripped() is telemetry: it flips on trip(), but a fake supervisor proves
    the flag and the containment call are decoupled (the kill is what matters)."""

    calls = []

    class FakeSup:
        path = "/fake/cg"
        pid = 12345

        def contain(self, reason="stop"):
            calls.append(reason)
            return []  # zero survivors

    from antfarm_c02_spine import SqliteAuditLog

    audit = SqliteAuditLog(":memory:")
    stop = CgroupEmergencyStop(FakeSup(), audit=audit, trace_id="t")
    assert stop.tripped() is False
    stop.trip("manual")
    # Trip invoked the EXTERNAL containment, not merely the flag.
    assert calls == ["manual"]
    assert stop.tripped() is True
    # Audit records emitted.
    kinds = [r.kind for r in audit.read_all()]
    assert kinds.count("governor_trip") == 1
    assert kinds.count("emergency_stop") == 1


def test_emergency_stop_implements_protocol():
    from antfarm_core import EmergencyStop

    class FakeSup:
        path = "/x"
        pid = None

        def contain(self, reason="stop"):
            return []

    stop = CgroupEmergencyStop(FakeSup())
    assert isinstance(stop, EmergencyStop)
