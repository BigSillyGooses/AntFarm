"""C2.2 public surface — the worker-in-sandbox compartment.

Re-exports the namespace+cgroup sandbox and its honest capability gate. The typed
``SandboxSpec`` / ``SandboxResult`` value objects + the ``Sandbox`` protocol this
implements live in :mod:`antfarm_core.worker`.
"""

from __future__ import annotations

from .sandbox import NamespaceSandbox, can_use_namespaces

__all__ = ["NamespaceSandbox", "can_use_namespaces"]
