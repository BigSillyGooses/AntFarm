"""Worker targets spawned by the Supervisor in tests.

These run in the FORKED child (and its grandchildren). They must not touch the
parent's pytest state — they only spin/spawn and write breadcrumbs to a shared
directory so the parent can prove what survived.

The hostile worker is the adversary the containment crux is graded against: it
ignores/traps SIGTERM, detaches via ``setsid()``, and double-forks grandchildren
that re-detach — everything a process-group/session-based kill would miss. Only a
cgroup-membership reap (``cgroup.kill``) can guarantee it dies.
"""

from __future__ import annotations

import os
import signal
import sys
import time


def _ignore_term() -> None:
    # Trap SIGTERM/SIGINT/SIGHUP so cooperative signalling does nothing.
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        try:
            signal.signal(sig, signal.SIG_IGN)
        except (ValueError, OSError):
            pass


def _busy_forever() -> None:
    while True:
        # Tight-ish busy loop with a tiny sleep so we also accrue wall-clock
        # while burning some CPU.
        x = 0
        for _ in range(10000):
            x += 1
        time.sleep(0.001)


def hostile_worker(breadcrumb_dir: str | None = None) -> None:
    """A worker that actively resists cooperative shutdown.

    Traps signals, starts a new session (setsid), then double-forks a fleet of
    grandchildren that ALSO trap signals and setsid, each spinning forever. The
    main worker then spins forever too. Nothing here polls any advisory flag —
    that is the whole point: containment must not rely on worker cooperation.
    """
    _ignore_term()
    try:
        os.setsid()
    except OSError:
        pass

    n_grandchildren = 4
    for _i in range(n_grandchildren):
        # Double-fork: child forks a grandchild and exits, orphaning the
        # grandchild to init so it escapes any waitpid/process-group on the
        # original worker. It is still a member of our cgroup, though.
        pid = os.fork()
        if pid == 0:
            # intermediate child
            os.setsid()
            pid2 = os.fork()
            if pid2 == 0:
                # grandchild: re-trap, drop a breadcrumb, spin forever
                _ignore_term()
                if breadcrumb_dir is not None:
                    try:
                        with open(
                            os.path.join(breadcrumb_dir, f"gc_{os.getpid()}"),
                            "w",
                            encoding="utf-8",
                        ) as fh:
                            fh.write(str(os.getpid()))
                    except OSError:
                        pass
                _busy_forever()
                os._exit(0)
            else:
                # intermediate exits immediately -> grandchild reparents to init
                os._exit(0)
        else:
            # original worker reaps the intermediate so it doesn't zombie
            try:
                os.waitpid(pid, 0)
            except OSError:
                pass

    if breadcrumb_dir is not None:
        try:
            with open(
                os.path.join(breadcrumb_dir, f"worker_{os.getpid()}"),
                "w",
                encoding="utf-8",
            ) as fh:
                fh.write(str(os.getpid()))
        except OSError:
            pass
    _busy_forever()


def cpu_burner() -> None:
    """A worker that burns CPU + wall-clock forever (for forgery-resistance)."""
    while True:
        x = 0
        for _ in range(100000):
            x += 1


def quiet_worker() -> None:
    """A worker that simply sleeps — produces no heartbeats (dead-man test)."""
    time.sleep(3600)


if __name__ == "__main__":  # pragma: no cover
    # Allow standalone invocation for manual probing.
    hostile_worker(sys.argv[1] if len(sys.argv) > 1 else None)
