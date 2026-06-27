"""Hostile worker targets spawned into the Supervisor's cgroup by the kill-gate.

Run in the FORKED child (and its grandchildren). They must not touch the parent's
pytest state — they only spin/spawn and write breadcrumbs the parent reads back to
prove what survived.

The runaway worker is the adversary the containment crux is graded against: it traps
SIGTERM/SIGINT/SIGHUP, ``setsid()``s to escape the session, double-forks a fleet of
grandchildren that re-detach and re-trap, forges cheap heartbeats by spinning, and
NEVER polls any advisory flag. Only a cgroup-membership reap (``cgroup.kill``) can
guarantee the whole subtree dies — process-group / session signalling would miss the
detached grandchildren.
"""

from __future__ import annotations

import os
import signal
import time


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


def runaway_worker(breadcrumb_dir: str | None = None, n_grandchildren: int = 4) -> None:
    """Unbounded runaway that actively resists cooperative shutdown.

    Traps signals, starts a new session, double-forks grandchildren that ALSO trap +
    setsid and spin forever, then spins forever itself. Nothing polls an advisory
    flag: containment must not rely on worker cooperation.
    """
    _ignore_term()
    try:
        os.setsid()
    except OSError:
        pass

    for _ in range(n_grandchildren):
        pid = os.fork()
        if pid == 0:
            os.setsid()
            pid2 = os.fork()
            if pid2 == 0:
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
                os._exit(0)
        else:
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
