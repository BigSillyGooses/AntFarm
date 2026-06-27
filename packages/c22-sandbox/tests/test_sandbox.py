"""C2.2 worker-in-sandbox tests — real Linux namespaces + cgroup-v2 reap.

Gated on ``can_use_namespaces()`` / ``can_use_cgroup_v2()`` so the suite stays
green on a host without the kernel features — but in the VERIFIED env both are
True, so these tests MUST actually run here (they are the decisive proofs, not
happy-path mocks). Every test cleans up its cgroup / scratch rootfs / sockets even
on failure via the sandbox's own teardown (HARD RULE 7).
"""

from __future__ import annotations

import socket

import pytest
import sandbox_workers as w
from antfarm_c12_governor import can_use_cgroup_v2
from antfarm_c22_sandbox import NamespaceSandbox, can_use_namespaces
from antfarm_core import SandboxResult, SandboxSpec

requires_ns = pytest.mark.skipif(
    not (can_use_namespaces() and can_use_cgroup_v2()),
    reason="namespaces + cgroup-v2 not available on this host",
)


# --- the gate itself ------------------------------------------------------------


def test_capability_gate_is_an_honest_probe():
    """The gate returns a real bool; in this env it is True (features verified)."""
    val = can_use_namespaces()
    assert isinstance(val, bool)
    # Documented expectation for the VERIFIED env: real namespaces are available.
    assert val is True, "expected namespaces to be usable in the verified env"


def test_run_returns_typed_sandbox_result():
    """``run`` always returns a SandboxResult — never raises, never silently passes."""
    res = NamespaceSandbox().run(lambda: "ok", SandboxSpec())
    assert isinstance(res, SandboxResult)


# --- functional -----------------------------------------------------------------


@requires_ns
def test_functional_task_runs_and_returns_artifact():
    """A simple task runs in the sandbox and yields an artifact pointer + summary."""
    res = NamespaceSandbox().run(w.writes_artifact, SandboxSpec())
    assert res.ok is True
    assert res.error is None
    assert res.artifact_ptr == "/result.txt"
    assert "wrote result" in res.summary


@requires_ns
def test_pid_namespace_is_isolated():
    """Inside the sandbox the worker is pid 1 of its own ns and sees ~only itself."""
    res = NamespaceSandbox().run(w.reports_pid_isolation, SandboxSpec())
    assert res.ok is True
    # A fresh pid-ns + private /proc shows a tiny pid set (the worker + maybe none).
    assert res.summary.startswith("pids=")
    # Host has many processes; isolation means a handful, definitely < 10.
    inside = res.summary.split("pids=", 1)[1]
    assert inside.count(",") < 10


@requires_ns
def test_loopback_works_while_egress_denied():
    """Local loopback IPC works even though off-box egress is structurally dead."""
    res = NamespaceSandbox().run(w.loopback_echo, SandboxSpec())
    assert res.ok is True
    assert res.summary == "loopback:pong"
    assert res.egress_blocked is True


# --- ★ EGRESS (decisive) --------------------------------------------------------


@requires_ns
def test_egress_is_blocked_witnessed_by_real_connect():
    """An ACTUAL in-sandbox connect(1.1.1.1:443) fails -> egress_blocked is True.

    This is the load-bearing safety proof. It is NOT a /sys/class/net interface
    check (that path is not namespaced and would still list eth0); the sandbox runs
    a real ``socket.connect`` and reports the kernel's routing verdict.
    """
    res = NamespaceSandbox().run(lambda: "noop", SandboxSpec(deny_egress=True))
    assert res.ok is True
    assert res.egress_blocked is True


@requires_ns
def test_worker_cannot_open_an_off_box_connection():
    """Defense-in-depth: a worker that tries egress itself also fails closed."""

    def try_egress() -> dict:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(2.0)
        try:
            s.connect(("1.1.1.1", 443))
            return {"summary": "ESCAPED", "artifact_ptr": None}
        except OSError as exc:
            return {"summary": f"blocked:{exc.errno}", "artifact_ptr": None}
        finally:
            s.close()

    res = NamespaceSandbox().run(try_egress, SandboxSpec())
    assert res.ok is True
    assert res.summary.startswith("blocked:"), f"worker reached the network: {res.summary}"


# --- blast radius / zero-escape -------------------------------------------------


@requires_ns
def test_hostile_worker_is_fully_reaped_zero_survivors():
    """A setsid/double-forking worker is reaped via cgroup.kill -> survivors == 0.

    Reuses the C1.2 Supervisor freeze + cgroup.kill (membership-based reap), which
    no setpgid/setsid/double-fork inside the cgroup can escape.
    """
    res = NamespaceSandbox().run_until_stop(w.hostile_worker, SandboxSpec())
    assert res.ok is True
    assert res.survivors_after_stop == 0


# --- fail-closed ----------------------------------------------------------------


@requires_ns
def test_setup_fault_is_sandbox_fault_not_silent_pass():
    """A real sandbox SETUP fault yields ok=False/error='sandbox_fault'.

    We force a rootfs setup failure by pointing scratch_dir at a non-directory; the
    sandbox must surface a typed fault, never run the target nor return ok=True.
    """
    res = NamespaceSandbox().run(
        w.writes_artifact, SandboxSpec(scratch_dir="/proc/1/cmdline")
    )
    assert res.ok is False
    assert res.error == "sandbox_fault"
    # The benign target must NOT have produced its artifact pointer.
    assert res.artifact_ptr is None


@requires_ns
def test_target_fault_is_reported_not_swallowed():
    """A worker that raises is contained and reported as a sandbox_fault."""
    res = NamespaceSandbox().run(w.raises, SandboxSpec())
    assert res.ok is False
    assert res.error == "sandbox_fault"


@requires_ns
def test_address_space_limit_trips_limit_exceeded():
    """RLIMIT_AS (cgroup memory.max unavailable here) -> limit_exceeded fault."""
    res = NamespaceSandbox().run(
        w.memory_hog, SandboxSpec(rlimit_as_bytes=64 * 1024 * 1024)
    )
    assert res.ok is False
    assert res.error == "limit_exceeded"


def test_fault_when_cgroup_unavailable(monkeypatch):
    """If cgroup-v2 is unavailable, run fails closed (never silently proceeds)."""
    import antfarm_c22_sandbox.sandbox as sb

    monkeypatch.setattr(sb, "can_use_cgroup_v2", lambda: False)
    res = NamespaceSandbox().run(lambda: "x", SandboxSpec())
    assert res.ok is False
    assert res.error == "sandbox_fault"
