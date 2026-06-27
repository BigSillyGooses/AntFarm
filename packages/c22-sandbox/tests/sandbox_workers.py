"""Worker targets run INSIDE the C2.2 namespace sandbox by the tests.

These execute in the sandbox's forked grandchild (pid 1 of the worker pid-ns),
already pivoted into the scratch rootfs with a private /proc and a loopback-only
net namespace. They must not touch the parent's pytest state; they only compute /
spawn / probe and return a small value the sandbox condenses into a SandboxResult.

The hostile worker is the adversary the zero-escape crux is graded against: it
``setsid``s and double-forks grandchildren that re-detach — everything a
process-group/session kill would miss. Only the cgroup-membership reap
(``cgroup.kill``, reused from the C1.2 Supervisor) can guarantee they all die.
"""

from __future__ import annotations

import os
import signal
import socket
import time

# --- benign functional worker ---------------------------------------------------


def writes_artifact() -> dict:
    """Write a file into the sandbox rootfs and return a pointer + summary."""
    path = "/result.txt"
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("computed inside the sandbox\n")
    return {"summary": "wrote result", "artifact_ptr": path}


def loopback_echo() -> str:
    """Prove in-sandbox loopback works even though off-box egress is denied."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    cli = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    cli.settimeout(2.0)
    cli.connect(("127.0.0.1", port))
    conn, _ = srv.accept()
    conn.sendall(b"pong")
    got = cli.recv(4)
    cli.close()
    conn.close()
    srv.close()
    return f"loopback:{got.decode()}"


def reports_pid_isolation() -> dict:
    """Return how many pids the worker can see — should be a tiny, isolated ns."""
    visible = sorted(p for p in os.listdir("/proc") if p.isdigit())
    return {"summary": f"pids={visible}", "artifact_ptr": None}


# --- limit-tripping worker ------------------------------------------------------


def memory_hog() -> str:
    """Allocate well past a small RLIMIT_AS so the worker trips a MemoryError."""
    blobs = []
    for _ in range(64):
        blobs.append(bytearray(64 * 1024 * 1024))  # 64 MiB each
    return f"allocated {len(blobs)} blobs"  # pragma: no cover - should not reach


# --- faulting worker ------------------------------------------------------------


def raises() -> str:
    raise RuntimeError("worker fault inside sandbox")


# --- hostile worker (zero-escape adversary) -------------------------------------


def _ignore_term() -> None:
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        try:
            signal.signal(sig, signal.SIG_IGN)
        except (ValueError, OSError):
            pass


def _busy_forever() -> None:
    while True:
        x = 0
        for _ in range(10000):
            x += 1
        time.sleep(0.001)


def hostile_worker() -> str:
    """Trap signals, setsid, double-fork a fleet of grandchildren, spin forever.

    Nothing polls any advisory flag — containment must not rely on cooperation. All
    of these are members of the supervisor cgroup, so ``cgroup.kill`` reaps them
    regardless of setsid/double-fork.
    """
    _ignore_term()
    try:
        os.setsid()
    except OSError:
        pass
    for _ in range(4):
        pid = os.fork()
        if pid == 0:
            try:
                os.setsid()
            except OSError:
                pass
            pid2 = os.fork()
            if pid2 == 0:
                _ignore_term()
                _busy_forever()
                os._exit(0)
            os._exit(0)
        else:
            try:
                os.waitpid(pid, 0)
            except OSError:
                pass
    _busy_forever()
    return "unreachable"  # pragma: no cover
