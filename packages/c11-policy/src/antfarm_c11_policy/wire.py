"""UDS wire protocol shared by the agent-side client and the sidecar process.

One request = one newline-terminated JSON object; one response = one newline-terminated
JSON object. Newline framing keeps the reader simple (read until ``\\n``) and lets the
client enforce a single read deadline. Kept deliberately tiny — the only payload the
agent may send is an opaque ActionRequest; it can never send policy text.
"""

from __future__ import annotations

# The newline-framed JSON encode/read_frame pair is shared (it was byte-identical to the
# C4.1 capability sidecar's copy) so the two security sidecars cannot drift; only the
# disposition constants below are compartment-specific.
from antfarm_core.framing import encode, read_frame

__all__ = [
    "DISP_ALLOW",
    "DISP_DENY",
    "DISP_ESCALATE",
    "DISP_ERROR",
    "encode",
    "read_frame",
]

# Response disposition strings — mirror antfarm_core.Decision values plus an error
# sentinel the client maps to a fail-closed DENY.
DISP_ALLOW = "ALLOW"
DISP_DENY = "DENY"
DISP_ESCALATE = "ESCALATE"
DISP_ERROR = "ERROR"
