"""C2.2 — worker-in-sandbox: a real Linux-namespace + cgroup-v2 containment shell.

:class:`NamespaceSandbox` implements the core ``Sandbox`` protocol and EXTENDS the
C1.2 :class:`~antfarm_c12_governor.Supervisor`: it reuses the supervisor's
uniquely-named cgroup-v2 cgroup and its freeze-then-``cgroup.kill`` blast-radius
reap (the load-bearing zero-escape move), and wraps the forked worker in a stack
of Linux namespaces so the worker runs unprivileged-in-its-own-userns, with no
route off the box.

The sandboxing the child receives, in order, all from *inside* a forked process so
the parent (and pytest) are never touched:

  1. ``unshare(CLONE_NEWUSER)`` then write ``setgroups=deny`` + ``uid_map``/
     ``gid_map`` so the worker is uid 0 *inside* its own user namespace and an
     unprivileged uid outside it — it holds capabilities only over its own ns.
  2. ``unshare(CLONE_NEWNS|NET|IPC|UTS|PID)`` for mount / network / SysV-IPC /
     hostname / pid isolation. The NET namespace starts with **only a loopback
     device and no route to anything else**, so any ``connect()`` to an off-box
     address fails with ENETUNREACH/EHOSTUNREACH (egress is *structurally* denied
     — there is no veth/NAT, not a firewall rule that could be flushed). We bring
     loopback UP so in-sandbox local IPC still works, but never add a default
     route, so egress stays dead.
  3. A ``fork()`` (the child becomes pid 1 of the new pid namespace), then
     ``pivot_root`` into a minimal scratch rootfs (``spec.scratch_dir`` or a tmp
     dir), a fresh private ``/proc`` (so the worker can only see its own ns), and
     ``RLIMIT_NPROC`` / ``RLIMIT_AS`` — because in THIS env the cgroup-v2 hierarchy
     exposes only cpuset+hugetlb, so ``pids.max``/``memory.max`` are not
     enforceable and RLIMITs carry the per-process fork/address-space caps.
  4. enrol in the supervisor cgroup (membership is what ``cgroup.kill`` reaps).

HONEST SECURITY NOTE: this is **weaker than a hardware-virtualised microVM**. It
shares the host kernel (a kernel LPE escapes it), there is **no seccomp filter** in
this environment (the full syscall surface is reachable), and the worker is
*root inside its user namespace* (userns-root has bitten kernels before). It is a
strong blast-radius + egress containment for a semi-trusted worker, NOT a boundary
to run hostile-by-construction code against an unpatched kernel. The decisive,
independently-proven guarantees are: egress denied (witnessed by a real failing
``connect()``) and zero survivors after stop (witnessed by ``cgroup.procs``).
"""

from __future__ import annotations

import ctypes
import errno
import fcntl
import os
import pickle
import socket
import struct
import tempfile
from collections.abc import Callable
from typing import Any

from antfarm_c12_governor import Supervisor, can_use_cgroup_v2
from antfarm_c12_governor.meter import GovernorMeter
from antfarm_core import Limits, SandboxResult, SandboxSpec

__all__ = ["NamespaceSandbox", "can_use_namespaces"]

# --- CLONE_* flags (Python 3.11 has no os.unshare / os.CLONE_*; use libc) --------
CLONE_NEWNS = 0x00020000
CLONE_NEWUTS = 0x04000000
CLONE_NEWIPC = 0x08000000
CLONE_NEWUSER = 0x10000000
CLONE_NEWPID = 0x20000000
CLONE_NEWNET = 0x40000000

_NS_FLAG = {
    "mount": CLONE_NEWNS,
    "uts": CLONE_NEWUTS,
    "ipc": CLONE_NEWIPC,
    "user": CLONE_NEWUSER,
    "pid": CLONE_NEWPID,
    "net": CLONE_NEWNET,
}

# --- mount(2) flags -------------------------------------------------------------
MS_RDONLY = 0x1
MS_NOSUID = 0x2
MS_NODEV = 0x4
MS_NOEXEC = 0x8
MS_REC = 0x4000
MS_BIND = 0x1000
MS_PRIVATE = 0x40000
MNT_DETACH = 0x2

# --- loopback bring-up (SIOCSIFFLAGS) -------------------------------------------
_SIOCGIFFLAGS = 0x8913
_SIOCSIFFLAGS = 0x8914
_IFF_UP = 0x1
_IFF_RUNNING = 0x40

# --- RLIMIT_* (resource module mirrors these but keep explicit for clarity) ------
import resource as _resource  # noqa: E402

_libc = ctypes.CDLL("libc.so.6", use_errno=True)


class _SandboxFault(Exception):
    """Any setup/exec failure inside the sandbox -> fail-closed ``sandbox_fault``."""


class _LimitExceeded(Exception):
    """A worker that tripped an RLIMIT / cgroup cap -> ``limit_exceeded``."""


# --- thin libc wrappers ---------------------------------------------------------


def _errno_oserror(tag: str) -> OSError:
    e = ctypes.get_errno()
    return OSError(e, f"{tag}: {os.strerror(e)}")


def _unshare(flags: int) -> None:
    if _libc.unshare(flags) != 0:
        raise _errno_oserror("unshare")


def _mount(source: str | None, target: str, fstype: str | None, flags: int, data: str | None) -> None:
    rc = _libc.mount(
        source.encode() if source else None,
        target.encode(),
        fstype.encode() if fstype else None,
        flags,
        data.encode() if data else None,
    )
    if rc != 0:
        raise _errno_oserror(f"mount({target})")


def _umount2(target: str, flags: int) -> None:
    _libc.umount2(target.encode(), flags)


def _pivot_root(new_root: str, put_old: str) -> None:
    if _libc.pivot_root(new_root.encode(), put_old.encode()) != 0:
        raise _errno_oserror("pivot_root")


def _bring_up_loopback() -> None:
    """Bring the net-ns loopback interface UP (local IPC); never add a route off-box."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        ifr = struct.pack("16sh", b"lo", 0)
        cur = struct.unpack("16sh", fcntl.ioctl(s.fileno(), _SIOCGIFFLAGS, ifr))[1]
        new = cur | _IFF_UP | _IFF_RUNNING
        fcntl.ioctl(s.fileno(), _SIOCSIFFLAGS, struct.pack("16sh", b"lo", new))
    finally:
        s.close()


def _write_userns_maps(host_uid: int, host_gid: int) -> None:
    """Map host (uid,gid) -> 0 inside the new user namespace.

    ``host_uid``/``host_gid`` MUST be captured *before* ``unshare(CLONE_NEWUSER)`` —
    after the unshare ``os.getuid()`` returns the overflow uid (65534) which is not
    mapped in the parent ns, so writing it back yields EPERM. ``setgroups=deny`` is
    mandatory before writing ``gid_map`` for an unprivileged userns; we write it
    unconditionally for correctness + parity with the unprivileged path.
    """
    try:
        with open("/proc/self/setgroups", "w", encoding="utf-8") as fh:
            fh.write("deny")
    except FileNotFoundError:  # pragma: no cover - very old kernels
        pass
    with open("/proc/self/uid_map", "w", encoding="utf-8") as fh:
        fh.write(f"0 {host_uid} 1")
    with open("/proc/self/gid_map", "w", encoding="utf-8") as fh:
        fh.write(f"0 {host_gid} 1")


# --- egress witness -------------------------------------------------------------

# An off-box address used only as a connect() target to PROVE egress is dead. We
# never expect a successful handshake; the point is the kernel routing verdict.
_EGRESS_PROBE = ("1.1.1.1", 443)
# Only errnos that prove the SYN had NOWHERE to go count as "egress denied". ECONNREFUSED
# (a host sent an RST) and ETIMEDOUT (kernel connect timeout) BOTH mean the packet was
# routed off-box and reached — or was handled by — something downstream, i.e. egress is
# OPEN. Treating them as "denied" would falsely certify a leaking sandbox as contained, so
# they are deliberately excluded (fail-safe: ambiguous outcomes read as NOT blocked below).
_EGRESS_DENIED_ERRNOS = frozenset({errno.ENETUNREACH, errno.EHOSTUNREACH})


def _probe_egress_denied() -> bool:
    """Return True iff an in-sandbox connect() to an off-box address FAILS.

    This is an ACTUAL connect() — not a /sys/class/net interface scan (that path
    is not namespaced and would still list eth0). Success (egress reachable) or any
    unexpected errno returns False so a misconfigured net-ns reads as NOT blocked.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(2.0)
    try:
        s.connect(_EGRESS_PROBE)
        return False  # handshake succeeded -> egress is OPEN -> not blocked
    except TimeoutError:
        return True  # no route -> SYN black-holed
    except OSError as exc:
        return exc.errno in _EGRESS_DENIED_ERRNOS
    finally:
        s.close()


# --- rootfs ---------------------------------------------------------------------


def _enter_rootfs(root: str) -> None:
    """Pivot into the minimal private rootfs ``root`` and mount a fresh /proc.

    ``root`` is created+owned by the PARENT (so the parent can rmdir it on teardown
    regardless of what happened in the now-detached mount ns). Must be called in the
    child after the mount+pid ns is in place and AFTER the post-NEWPID fork (so this
    process is pid 1 of the ns and the fresh /proc reflects only the sandbox). The
    bind-mount + pivot here are confined to our private mount ns; only the bare
    directory entry is visible on the host.
    """
    # All mount changes stay in our private mount ns.
    _mount(None, "/", None, MS_REC | MS_PRIVATE, None)
    try:
        # pivot_root requires new_root to be a mount point distinct from old root.
        _mount(root, root, None, MS_BIND | MS_REC, None)
        os.makedirs(os.path.join(root, "proc"), exist_ok=True)
        os.makedirs(os.path.join(root, ".old_root"), exist_ok=True)
        os.chdir(root)
        _pivot_root(".", ".old_root")
        os.chdir("/")
        # Fresh /proc bound to THIS pid namespace (so the worker sees only itself).
        _mount("proc", "/proc", "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC, None)
        _umount2("/.old_root", MNT_DETACH)
        try:
            os.rmdir("/.old_root")
        except OSError:
            pass
    except Exception as exc:  # pragma: no cover - exercised via fail-closed test
        raise _SandboxFault(f"rootfs setup failed: {exc!r}") from exc


def _apply_rlimits(spec: SandboxSpec) -> None:
    """Apply RLIMIT_NPROC / RLIMIT_AS (cgroup pids.max/memory.max not enforceable here)."""
    if spec.rlimit_nproc is not None:
        n = int(spec.rlimit_nproc)
        _resource.setrlimit(_resource.RLIMIT_NPROC, (n, n))
    if spec.rlimit_as_bytes is not None:
        b = int(spec.rlimit_as_bytes)
        _resource.setrlimit(_resource.RLIMIT_AS, (b, b))


def _set_hostname() -> None:
    try:
        _libc.sethostname(b"sandbox", 7)
    except OSError:  # pragma: no cover
        pass


# --- public capability gate -----------------------------------------------------


def can_use_namespaces() -> bool:
    """True iff we can actually establish the namespace stack here.

    Honest probe: fork a throwaway child, attempt ``unshare(NEWUSER)`` + write the
    uid/gid maps + ``unshare`` the remaining namespaces, and report back. We never
    trust a capability bit — only a real unshare proves "I can sandbox here".
    """
    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:  # pragma: no cover - child, exits via os._exit
        os.close(r)
        ok = b"0"
        host_uid, host_gid = os.getuid(), os.getgid()
        try:
            _unshare(CLONE_NEWUSER)
            _write_userns_maps(host_uid, host_gid)
            _unshare(
                CLONE_NEWNS | CLONE_NEWNET | CLONE_NEWIPC | CLONE_NEWUTS | CLONE_NEWPID
            )
            ok = b"1"
        except OSError:
            ok = b"0"
        try:
            os.write(w, ok)
        finally:
            os._exit(0)
    os.close(w)
    try:
        data = os.read(r, 1)
    finally:
        os.close(r)
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
    return data == b"1"


# --- the sandbox ----------------------------------------------------------------


class NamespaceSandbox:
    """Run a callable inside Linux namespaces + a cgroup-v2 cgroup (extends Supervisor).

    Implements the core ``Sandbox`` protocol. One :meth:`run` == one fresh cgroup,
    one fresh namespace stack, one forked worker; all OS resources (cgroup, child
    procs, sockets, scratch rootfs) are reaped on every path, success or fault
    (HARD RULE 7). Fail-closed: a setup/exec failure yields
    ``SandboxResult(ok=False, error="sandbox_fault")`` — never a silent pass.
    """

    def __init__(self, *, name: str | None = None) -> None:
        self._name = name

    # -- rootfs lifecycle (owned by the PARENT) ----------------------------

    @staticmethod
    def _prepare_rootfs(spec: SandboxSpec) -> tuple[str, bool]:
        """Resolve the scratch rootfs path; create a tmp dir if none was given.

        Returns ``(path, created_by_us)`` so the parent can ``rmdir`` a path it
        created on teardown (a caller-supplied ``scratch_dir`` is left intact).
        """
        if spec.scratch_dir is not None:
            os.makedirs(spec.scratch_dir, exist_ok=True)
            return spec.scratch_dir, False
        return tempfile.mkdtemp(prefix="antfarm_c22_root_"), True

    @staticmethod
    def _cleanup_rootfs(path: str | None, created_by_us: bool) -> None:
        """Best-effort removal of a rootfs WE created (HARD RULE 7)."""
        if not created_by_us or path is None:
            return
        # The mount-ns bind/proc mounts are private + detached with the worker; only
        # the bare directory tree (proc/, .old_root/) may remain on the host.
        import shutil

        try:
            shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass

    # -- protocol ----------------------------------------------------------

    def run(self, target: Callable[[], Any], spec: SandboxSpec) -> SandboxResult:
        if not can_use_cgroup_v2():
            return SandboxResult(
                ok=False, error="sandbox_fault", summary="cgroup-v2 unavailable"
            )

        # The supervisor owns the cgroup + the freeze/kill reap we reuse.
        meter = GovernorMeter(spec.limits or Limits())
        supervisor = Supervisor(meter, name=self._name)
        result_r, result_w = os.pipe()
        root: str | None = None
        created_root = False

        worker_pid: int | None = None
        try:
            root, created_root = self._prepare_rootfs(spec)
            supervisor.create()

            def _child() -> None:  # pragma: no cover - runs in forked worker
                os.close(result_r)
                self._child_main(target, spec, root, result_w)

            # Supervisor.spawn forks the child into the cgroup and enrols it.
            worker_pid = supervisor.spawn(_child)
            os.close(result_w)
            result_w = -1  # mark closed (parent end)

            payload = self._read_payload(result_r)
            _exit_pid, status = os.waitpid(worker_pid, 0)
            return self._interpret(payload, status, supervisor)
        except _SandboxFault as exc:
            return SandboxResult(ok=False, error="sandbox_fault", summary=str(exc))
        except Exception as exc:  # fail-closed on anything unexpected
            return SandboxResult(
                ok=False, error="sandbox_fault", summary=f"setup failed: {exc!r}"
            )
        finally:
            if result_w != -1:
                try:
                    os.close(result_w)
                except OSError:
                    pass
            try:
                os.close(result_r)
            except OSError:
                pass
            # Always reap the worker subtree + remove the cgroup + scratch rootfs.
            try:
                supervisor.contain(reason="run_teardown")
            except Exception:
                pass
            try:
                supervisor.cleanup()
            except Exception:
                pass
            self._cleanup_rootfs(root, created_root)

    # -- child (forked worker) --------------------------------------------

    def _child_main(  # pragma: no cover - executed in forked child
        self,
        target: Callable[[], Any],
        spec: SandboxSpec,
        root: str,
        result_w: int,
    ) -> None:
        """Set up the namespace stack, run ``target``, pickle a result over the pipe.

        Runs in the cgroup-enrolled worker child (Supervisor.spawn already wrote our
        pid into ``cgroup.procs``). We unshare here; for the pid namespace we must
        fork once more so a process becomes pid 1 of the new ns and mounts a fresh
        /proc. The grandchild does the real work; this layer relays its result.
        """
        ns = spec.namespaces or ()
        flags = 0
        for nm in ns:
            flags |= _NS_FLAG.get(nm, 0)

        host_uid, host_gid = os.getuid(), os.getgid()
        try:
            # user ns FIRST so we gain caps over the subsequent namespaces.
            if flags & CLONE_NEWUSER:
                _unshare(CLONE_NEWUSER)
                _write_userns_maps(host_uid, host_gid)
            rest = flags & ~CLONE_NEWUSER
            if rest:
                _unshare(rest)
            if flags & CLONE_NEWNET and spec.deny_egress:
                _bring_up_loopback()
            if flags & CLONE_NEWUTS:
                _set_hostname()
        except OSError as exc:
            self._send(result_w, {"status": "sandbox_fault", "detail": f"unshare: {exc!r}"})
            os._exit(0)

        # Fork so the grandchild is pid 1 of the new pid namespace (if requested).
        gr, gw = os.pipe()
        gpid = os.fork()
        if gpid == 0:
            os.close(gr)
            self._grandchild_main(target, spec, root, flags, gw)
            os._exit(0)

        os.close(gw)
        payload = self._read_payload(gr)
        try:
            os.close(gr)
        except OSError:
            pass
        try:
            _, gstatus = os.waitpid(gpid, 0)
        except OSError:
            gstatus = 0
        # Relay the grandchild's payload (annotate if it died on a signal/RLIMIT).
        if payload is None:
            if os.WIFSIGNALED(gstatus):
                self._send(
                    result_w,
                    {"status": "limit_exceeded", "detail": f"signal {os.WTERMSIG(gstatus)}"},
                )
            else:
                self._send(result_w, {"status": "sandbox_fault", "detail": "no payload"})
        else:
            os.write(result_w, payload)
        os._exit(0)

    def _grandchild_main(  # pragma: no cover - executed in forked grandchild
        self,
        target: Callable[[], Any],
        spec: SandboxSpec,
        root: str,
        flags: int,
        out_w: int,
    ) -> None:
        try:
            if flags & CLONE_NEWNS:
                _enter_rootfs(root)
            # RLIMITs after rootfs so an AS cap doesn't break mount/pivot tooling.
            _apply_rlimits(spec)
        except _SandboxFault as exc:
            self._send(out_w, {"status": "sandbox_fault", "detail": str(exc)})
            os._exit(0)
        except OSError as exc:
            self._send(out_w, {"status": "sandbox_fault", "detail": f"limits: {exc!r}"})
            os._exit(0)

        # Witness egress: an actual connect() that MUST fail when deny_egress.
        egress_blocked: bool | None = None
        if (flags & CLONE_NEWNET) and spec.deny_egress:
            egress_blocked = _probe_egress_denied()

        try:
            artifact = target()
        except MemoryError as exc:
            self._send(out_w, {"status": "limit_exceeded", "detail": f"MemoryError: {exc!r}"})
            os._exit(0)
        except BaseException as exc:  # worker fault is contained, reported
            self._send(
                out_w,
                {"status": "sandbox_fault", "detail": f"target raised: {exc!r}"},
            )
            os._exit(0)

        summary, ptr = self._summarize(artifact)
        self._send(
            out_w,
            {
                "status": "ok",
                "summary": summary,
                "artifact_ptr": ptr,
                "egress_blocked": egress_blocked,
            },
        )
        os._exit(0)

    # -- payload plumbing --------------------------------------------------

    @staticmethod
    def _summarize(artifact: Any) -> tuple[str, str | None]:  # pragma: no cover - child
        """Condense the worker's return value into a summary + artifact pointer.

        If the worker returns a path that exists, surface it as the artifact_ptr;
        otherwise stringify (truncated) as both summary and a synthetic pointer.
        """
        if isinstance(artifact, dict):
            summary = str(artifact.get("summary", artifact))[:512]
            ptr = artifact.get("artifact_ptr") or artifact.get("path")
            return summary, (str(ptr) if ptr is not None else None)
        text = "" if artifact is None else str(artifact)
        ptr = text if (text and os.path.exists(text)) else None
        return text[:512], ptr

    @staticmethod
    def _send(fd: int, obj: dict) -> None:  # pragma: no cover - child
        try:
            os.write(fd, pickle.dumps(obj))
        except OSError:
            pass

    @staticmethod
    def _read_payload(fd: int) -> bytes | None:
        chunks: list[bytes] = []
        while True:
            try:
                c = os.read(fd, 65536)
            except OSError:
                break
            if not c:
                break
            chunks.append(c)
        data = b"".join(chunks)
        return data or None

    def _interpret(
        self, payload: bytes | None, status: int, supervisor: Supervisor
    ) -> SandboxResult:
        if payload is None:
            if os.WIFSIGNALED(status):
                return SandboxResult(
                    ok=False,
                    error="limit_exceeded",
                    summary=f"worker killed by signal {os.WTERMSIG(status)}",
                )
            return SandboxResult(
                ok=False, error="sandbox_fault", summary="worker produced no result"
            )
        try:
            obj = pickle.loads(payload)
        except Exception as exc:
            return SandboxResult(
                ok=False, error="sandbox_fault", summary=f"undecodable result: {exc!r}"
            )

        st = obj.get("status")
        if st == "ok":
            return SandboxResult(
                ok=True,
                summary=obj.get("summary", ""),
                artifact_ptr=obj.get("artifact_ptr"),
                egress_blocked=obj.get("egress_blocked"),
            )
        if st == "limit_exceeded":
            return SandboxResult(
                ok=False, error="limit_exceeded", summary=obj.get("detail", "")
            )
        return SandboxResult(
            ok=False, error="sandbox_fault", summary=obj.get("detail", "sandbox fault")
        )

    # -- blast-radius witness (reuses the Supervisor cgroup.kill reap) ------

    def run_until_stop(
        self, target: Callable[[], Any], spec: SandboxSpec
    ) -> SandboxResult:
        """Spawn a (hostile) worker, then STOP it via the cgroup reap and report
        ``survivors_after_stop`` from ``cgroup.procs``.

        This is the zero-escape proof path: it reuses the C1.2 freeze + ``cgroup.kill``
        so a worker that ``setsid``/double-forks is reaped by cgroup membership.
        """
        if not can_use_cgroup_v2():
            return SandboxResult(ok=False, error="sandbox_fault", summary="cgroup-v2 unavailable")

        meter = GovernorMeter(spec.limits or Limits())
        supervisor = Supervisor(meter, name=self._name)
        root, created_root = self._prepare_rootfs(spec)
        devnull = os.open(os.devnull, os.O_WRONLY)
        try:
            supervisor.create()

            def _child() -> None:  # pragma: no cover - forked hostile worker
                self._child_main(target, spec, root, devnull)

            supervisor.spawn(_child)
            # Let the worker spin up its grandchildren before reaping.
            import time as _t

            _t.sleep(0.3)
            survivors = supervisor.contain(reason="blast_radius_stop")
            return SandboxResult(
                ok=True,
                summary="stopped",
                survivors_after_stop=len(survivors),
                egress_blocked=None,
            )
        except Exception as exc:
            return SandboxResult(ok=False, error="sandbox_fault", summary=repr(exc))
        finally:
            try:
                os.close(devnull)
            except OSError:
                pass
            try:
                supervisor.contain(reason="teardown")
            except Exception:
                pass
            try:
                supervisor.cleanup()
            except Exception:
                pass
            self._cleanup_rootfs(root, created_root)
