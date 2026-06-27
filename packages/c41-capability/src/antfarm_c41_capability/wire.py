"""UDS wire protocol shared by the agent-side capability client and the broker sidecar.

One request = one newline-terminated JSON object; one response = one newline-terminated
JSON object. Newline framing keeps the reader simple (read until ``\\n``) and lets the
client enforce a single read deadline.

The only payloads the agent may send are an *issuance request* (identity/purpose/scope)
or a *verification request* (an opaque token + the action/resource it is being used for).
The agent can never send the signing key, policy text, or a MAC the broker would trust:
the key lives and dies inside the sidecar.
"""

from __future__ import annotations

# The newline-framed JSON encode/read_frame pair is shared (it was byte-identical to the
# C1.1 policy sidecar's copy) so the two security sidecars cannot drift; only the
# opcode/disposition constants below are compartment-specific.
from antfarm_core.framing import encode, read_frame

__all__ = [
    "OP_ISSUE",
    "OP_VERIFY",
    "DISP_GRANT",
    "DISP_DENY",
    "DISP_OK",
    "DISP_REJECT",
    "DISP_ERROR",
    "encode",
    "read_frame",
]

# Request opcodes.
OP_ISSUE = "ISSUE"
OP_VERIFY = "VERIFY"

# Response disposition strings.
DISP_GRANT = "GRANT"  # issue succeeded -> token in response
DISP_DENY = "DENY"  # issue denied (deny-by-default / over-scope)
DISP_OK = "OK"  # verify -> True
DISP_REJECT = "REJECT"  # verify -> False
DISP_ERROR = "ERROR"  # sidecar-side error sentinel (client maps to fail-closed)
