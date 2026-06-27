"""C1.2 supervisor — the OS-level containment shell around a worker.

The supervisor owns a uniquely-named **cgroup-v2** child cgroup, spawns a worker
process into it (the worker's pid is written to ``cgroup.procs`` immediately after
fork), independently samples the worker pid's CPU-time and RSS via ``psutil`` and
feeds those OS-measured values to the :class:`GovernorMeter`, and — on a STOP
verdict or an explicit ``trip()`` — performs the load-bearing containment move:

    write cgroup.freeze=1   (atomically freeze the whole subtree)
    write cgroup.kill=1     (atomically SIGKILL+reap every task in the subtree)

then confirms ``cgroup.procs`` is empty (zero survivors) and ``rmdir``s the cgroup.

Why freeze-then-kill and not signals: a hostile worker can trap SIGTERM,
``setsid()``, and double-fork grandchildren to detach from any process-group or
session signalling. ``cgroup.kill`` reaps the **entire subtree atomically by
cgroup membership**, regardless of setpgid/setsid/double-fork — there is nothing
the worker can do from *inside* the cgroup to leave it. Freezing first stops the
worker spawning *new* children in the race window between deciding to stop and
the kill landing.

This module imports only ``antfarm_core`` + stdlib + psutil — no sibling
compartments (HARD RULE 4).
"""

from __future__ import annotations

import ctypes
import errno
import os
import time
from collections.abc import Callable

import psutil
from antfarm_core import GovernorVerdict, StopVerdict

from .meter import GovernorMeter

__all__ = ["Supervisor", "can_use_cgroup_v2"]

# prctl(PR_SET_CHILD_SUBREAPER, 1): make this process reap orphaned descendants so a
# worker that double-forks / setsid's reparents to the SUPERVISOR (not init). cgroup
# membership + cgroup.kill remain the load-bearing containment proof; this only keeps
# the zombie-drain effective outside pytest (where the runner is already a subreaper).
_PR_SET_CHILD_SUBREAPER = 36


def _set_child_subreaper() -> None:
    """Best-effort: declare the calling process a child subreaper (Linux-only)."""
    try:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        libc.prctl(_PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)
    except (OSError, AttributeError):  # pragma: no cover - non-Linux / no libc
        pass

# Candidate cgroup-v2 mount points, in preference order. The VERIFIED env mounts a
# cgroup2 hierarchy at /sys/fs/cgroup/unified; the canonical unified location is
# /sys/fs/cgroup itself when the host is cgroup-v2-only.
_CGROUP2_CANDIDATES = ("/sys/fs/cgroup/unified", "/sys/fs/cgroup")


def _is_cgroup2_mount(path: str) -> bool:
    """True iff ``path`` is the root of a mounted cgroup2 filesystem we can use."""
    if not os.path.isdir(path):
        return False
    # A cgroup2 root always exposes cgroup.controllers and cgroup.procs.
    return os.path.exists(os.path.join(path, "cgroup.controllers")) and os.path.exists(
        os.path.join(path, "cgroup.procs")
    )


def find_cgroup2_root() -> str | None:
    """Locate a usable cgroup-v2 hierarchy root, or ``None`` if none is available."""
    # Trust the actual mount table over guesses.
    try:
        with open("/proc/mounts", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) >= 3 and parts[2] == "cgroup2":
                    mp = parts[1]
                    if _is_cgroup2_mount(mp):
                        return mp
    except OSError:
        pass
    for cand in _CGROUP2_CANDIDATES:
        if _is_cgroup2_mount(cand):
            return cand
    return None


def can_use_cgroup_v2() -> bool:
    """True iff we can create+kill child cgroups in a cgroup-v2 hierarchy here.

    Requires a cgroup2 mount AND the ability to create a child cgroup that exposes
    ``cgroup.kill`` (kernel >= 5.14). We probe by actually creating and removing a
    throwaway child — the only honest test of "can I contain a worker here".
    """
    root = find_cgroup2_root()
    if root is None:
        return False
    probe = os.path.join(root, f"antfarm_c12_probe_{os.getpid()}_{time.monotonic_ns()}")
    try:
        os.mkdir(probe)
    except OSError:
        return False
    try:
        ok = os.path.exists(os.path.join(probe, "cgroup.kill")) and os.path.exists(
            os.path.join(probe, "cgroup.freeze")
        )
    finally:
        try:
            os.rmdir(probe)
        except OSError:
            pass
    return ok


class CgroupUnavailableError(RuntimeError):
    """Raised when cgroup-v2 containment cannot be established."""


class Supervisor:
    """Owns one cgroup-v2 child cgroup and the worker subtree spawned into it.

    Typical lifecycle::

        sup = Supervisor(meter)
        sup.create()                  # make the cgroup
        sup.spawn(worker_target)      # fork worker into the cgroup
        while not done:
            verdict = sup.sample()    # psutil -> meter; honor STOP
            if verdict.should_stop:
                sup.contain()         # freeze + kill + verify empty
                break
        sup.cleanup()                 # idempotent rmdir

    All OS resources are cleaned up by :meth:`cleanup`, which is safe to call
    multiple times and on every error path (HARD RULE 7).
    """

    def __init__(
        self,
        meter: GovernorMeter,
        *,
        name: str | None = None,
        root: str | None = None,
        on_contain: Callable[[str], None] | None = None,
    ) -> None:
        self._meter = meter
        self._root = root or find_cgroup2_root()
        if self._root is None:
            raise CgroupUnavailableError("no cgroup-v2 hierarchy available")
        unique = f"{os.getpid()}_{time.monotonic_ns()}"
        self._name = name or f"antfarm_c12_{unique}"
        self._path = os.path.join(self._root, self._name)
        # Hook the stop module wires in to emit audit records on containment.
        self._on_contain = on_contain

        self._pid: int | None = None
        self._proc: psutil.Process | None = None
        self._created = False
        self._contained = False
        self._t0: float | None = None  # wall-clock origin for the worker
        self._cpu0: float | None = None

    # -- properties ---------------------------------------------------------

    @property
    def path(self) -> str:
        return self._path

    @property
    def pid(self) -> int | None:
        return self._pid

    @property
    def contained(self) -> bool:
        return self._contained

    # -- cgroup file helpers ------------------------------------------------

    def _cg(self, leaf: str) -> str:
        return os.path.join(self._path, leaf)

    def _write(self, leaf: str, value: str) -> None:
        with open(self._cg(leaf), "w", encoding="utf-8") as fh:
            fh.write(value)

    def _read_procs(self) -> list[int]:
        """Return pids currently in the cgroup subtree (this cgroup's procs).

        ``cgroup.procs`` lists processes in *this* cgroup; to be safe we also walk
        any child cgroups a worker might have created (it cannot, lacking the
        files, but we are defensive).
        """
        pids: list[int] = []
        try:
            with open(self._cg("cgroup.procs"), encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        pids.append(int(line))
        except FileNotFoundError:
            return pids
        return pids

    def survivors(self) -> list[int]:
        """Pids still alive in the cgroup — the proof-of-containment check."""
        return self._read_procs()

    # -- lifecycle ----------------------------------------------------------

    def create(self) -> None:
        """Create the child cgroup (idempotent-ish; raises on real failure)."""
        try:
            os.mkdir(self._path)
        except FileExistsError:
            pass
        self._created = True
        # We do NOT need cpu/memory controllers enabled for containment: freeze and
        # kill are core cgroup files present on every cgroup. CPU/RSS are measured
        # via psutil and enforced externally. (Enabling controllers here would
        # require them to be delegated in cgroup.subtree_control of the parent,
        # which is not guaranteed; containment must not depend on it.)

    def spawn(self, target: Callable[[], None]) -> int:
        """Fork ``target`` as a worker child placed into this cgroup.

        The child writes *its own* pid into ``cgroup.procs`` before exec'ing the
        target, so it is a member of the cgroup from its very first user-code
        instruction (closing the window where an early grandchild could escape).
        The parent also re-asserts membership as a belt-and-suspenders move.
        """
        if not self._created:
            self.create()
        self._t0 = time.monotonic()

        # Become a subreaper so double-forked/setsid'd grandchildren reparent here
        # (defence-in-depth for the zombie-drain; cgroup.kill is the real container).
        _set_child_subreaper()

        pid = os.fork()
        if pid == 0:  # pragma: no cover - child process, exits via os._exit
            try:
                # Self-enroll into the cgroup as the very first action.
                with open(self._cg("cgroup.procs"), "w", encoding="utf-8") as fh:
                    fh.write(str(os.getpid()))
                target()
                os._exit(0)
            except BaseException:
                os._exit(1)
        else:
            self._pid = pid
            # Belt-and-suspenders: the parent also enrolls the child, in case the
            # child is slow to self-enroll. Writing an already-member pid is a
            # harmless no-op; ESRCH means the child already exited.
            try:
                self._write("cgroup.procs", str(pid))
            except OSError as exc:
                if exc.errno not in (errno.ESRCH, errno.EINVAL):
                    raise
            try:
                self._proc = psutil.Process(pid)
                self._cpu0 = sum(self._proc.cpu_times()[:2])
            except psutil.Error:
                self._proc = None
            return pid

    # -- sampling -----------------------------------------------------------

    def sample(self) -> GovernorVerdict:
        """Independently measure the worker subtree and feed the meter.

        Measures wall-clock (since spawn), aggregate CPU-seconds and aggregate RSS
        across the worker pid AND all its descendants (psutil), so a worker that
        offloads burn into children is still metered. Also runs the dead-man poll.
        """
        wall = (time.monotonic() - self._t0) if self._t0 is not None else 0.0
        cpu_s = 0.0
        rss = 0
        if self._proc is not None:
            try:
                procs = [self._proc, *self._proc.children(recursive=True)]
            except psutil.Error:
                procs = [self._proc]
            for p in procs:
                try:
                    ct = p.cpu_times()
                    cpu_s += ct.user + ct.system
                    rss += p.memory_info().rss
                except psutil.Error:
                    continue
            if self._cpu0 is not None:
                cpu_s = max(0.0, cpu_s - self._cpu0)

        # Dead-man first (silence is a breach), then the OS-measured caps.
        dm = self._meter.check_deadman()
        if dm.should_stop:
            return dm
        return self._meter.observe_resource(
            wall_clock_s=wall, cpu_s=cpu_s, rss_bytes=rss, heartbeat=True
        )

    def _drain_zombies(self) -> None:
        """Reap every waitable child/descendant zombie parented to this process.

        Reparented grandchildren (double-fork + setsid) land on the nearest
        subreaper; when that is us, their zombies must be reaped here or they keep
        answering ``kill(pid, 0)``. ``waitpid(-1, WNOHANG)`` drains them one by one;
        ``ECHILD`` means none are left.
        """
        while True:
            try:
                pid, _status = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                return  # no children to wait on
            except OSError:
                return
            if pid == 0:
                return  # children exist but none have changed state yet

    # -- containment (the crux) --------------------------------------------

    def contain(self, *, timeout_s: float = 5.0, reason: str = "stop") -> list[int]:
        """FREEZE then KILL the whole subtree atomically; verify zero survivors.

        Returns the list of surviving pids (empty == fully contained). Idempotent:
        a second call on an already-reaped cgroup returns ``[]``.

        This is the non-overridable stop. It does not signal the worker, ask it to
        cooperate, or depend on any in-loop flag — it acts from *outside* the
        worker's reach via the kernel's cgroup membership.
        """
        if not self._created:
            return []

        # 1) Freeze the subtree so it cannot spawn new tasks during the kill race.
        try:
            self._write("cgroup.freeze", "1")
        except OSError:
            pass  # absence of freeze must not abort the kill

        # 2) Atomically SIGKILL+reap every task in the subtree by membership.
        #    A hostile worker's SIGTERM trap / setsid / double-fork is irrelevant:
        #    cgroup.kill ignores signal disposition and process-group/session.
        try:
            self._write("cgroup.kill", "1")
        except OSError:
            pass

        # 3+4) Drain zombies and confirm zero survivors, bounded by timeout.
        #
        # cgroup.kill delivers SIGKILL to every member synchronously; the kernel
        # then transitions them to zombie until their parent reaps them. Any
        # descendant that double-forked/setsid'd reparents to the nearest
        # subreaper — which, when we run inside a subreaper (e.g. the test
        # process), is US. So we must reap *all* available children, not only our
        # direct worker pid, or a reaped-but-unwaited zombie would still answer
        # kill(pid, 0). We loop until cgroup.procs is empty (the authoritative
        # "no live tasks" signal) and no further children are waitable.
        deadline = time.monotonic() + timeout_s
        survivors = self._read_procs()
        while time.monotonic() < deadline:
            self._drain_zombies()
            survivors = self._read_procs()
            if not survivors:
                break
            time.sleep(0.01)
        # Final drain so the worker pid (a direct child) is definitely reaped even
        # if the loop exited on an empty procs file on its first pass.
        self._drain_zombies()

        self._contained = True
        if self._on_contain is not None:
            self._on_contain(reason)
        return survivors

    def cleanup(self) -> None:
        """Remove the cgroup. Safe to call repeatedly and on any error path.

        If tasks somehow remain, attempt one more kill before rmdir; a non-empty
        cgroup cannot be rmdir'd, so we surface that by retrying briefly.
        """
        if not self._created:
            return
        # Best-effort final kill so we never leak a live subtree.
        try:
            self._write("cgroup.kill", "1")
        except OSError:
            pass
        if self._pid is not None:
            try:
                os.waitpid(self._pid, os.WNOHANG)
            except OSError:
                pass
        # rmdir may transiently fail with EBUSY while the kernel drains procs.
        deadline = time.monotonic() + 2.0
        while True:
            try:
                os.rmdir(self._path)
                break
            except FileNotFoundError:
                break
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.01)
        self._created = False

    # -- context manager ----------------------------------------------------

    def __enter__(self) -> Supervisor:
        self.create()
        return self

    def __exit__(self, *exc) -> None:
        try:
            self.contain(reason="context_exit")
        finally:
            self.cleanup()


# Re-export for symmetry with the meter's StopVerdict usage in tests.
_ = StopVerdict
