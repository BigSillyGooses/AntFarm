"""C2.2 — Worker-in-sandbox (Linux namespaces + cgroup-v2, extends the C1.2 Supervisor).

The sandbox forks a worker into a uniquely-named cgroup-v2 cgroup (reusing the C1.2
:class:`~antfarm_c12_governor.Supervisor` freeze + ``cgroup.kill`` reap for
zero-escape blast-radius), then wraps it in a stack of Linux namespaces
(user/mount/pid/net/ipc/uts). The net namespace has only loopback and no route
off-box, so egress is structurally denied; RLIMIT_NPROC/RLIMIT_AS bound the worker
because cgroup ``memory.max``/``pids.max`` are not enforceable in this env.

Public surface: :mod:`.contract`.
"""

from __future__ import annotations

from .contract import NamespaceSandbox, can_use_namespaces

__version__ = "0.0.0"

__all__ = ["NamespaceSandbox", "can_use_namespaces"]
