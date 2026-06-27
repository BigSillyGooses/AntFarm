"""Public surface of C2.1 — the typed tool-call layer.

Re-exports the registry + broker. Everything a consumer (the assembled SingleWorker,
or tests) needs is importable from here, mirroring the sibling packages' convention.
"""

from __future__ import annotations

from antfarm_c21_tools.broker import ControlPlaneToolBroker
from antfarm_c21_tools.registry import (
    RegisteredTool,
    ToolRegistry,
    ValidationOutcome,
)

__all__ = [
    "ToolRegistry",
    "ControlPlaneToolBroker",
    "RegisteredTool",
    "ValidationOutcome",
]
