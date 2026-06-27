"""C2.1 — Typed tool-call layer.

Real Inspect AI tool machinery (JSON-Schema validation via ``validate_tool_input`` +
``ToolParams``/``ToolDef``) for the typed contract, routed through the control-plane
chokepoint (``antfarm_core.Disposer``) so every tool call is schema-validated,
scope-checked, policy-mediated, and committed exactly once.

Public surface lives in :mod:`antfarm_c21_tools.contract`; re-exported here.
"""

from antfarm_c21_tools.contract import (
    ControlPlaneToolBroker,
    RegisteredTool,
    ToolRegistry,
    ValidationOutcome,
)

__version__ = "0.0.0"

__all__ = [
    "ToolRegistry",
    "ControlPlaneToolBroker",
    "RegisteredTool",
    "ValidationOutcome",
]
