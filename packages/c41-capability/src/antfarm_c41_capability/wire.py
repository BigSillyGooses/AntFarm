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

import json
from typing import Any

# Request opcodes.
OP_ISSUE = "ISSUE"
OP_VERIFY = "VERIFY"

# Response disposition strings.
DISP_GRANT = "GRANT"  # issue succeeded -> token in response
DISP_DENY = "DENY"  # issue denied (deny-by-default / over-scope)
DISP_OK = "OK"  # verify -> True
DISP_REJECT = "REJECT"  # verify -> False
DISP_ERROR = "ERROR"  # sidecar-side error sentinel (client maps to fail-closed)


def encode(obj: dict[str, Any]) -> bytes:
    """Encode a frame: compact JSON + a single trailing newline."""
    return (json.dumps(obj, separators=(",", ":")) + "\n").encode("utf-8")


def read_frame(sock, max_bytes: int = 1 << 20) -> dict[str, Any]:
    """Read one newline-terminated JSON frame from a connected stream socket.

    Raises ``ConnectionError`` on EOF before a newline, ``ValueError`` on oversize or
    malformed JSON. The caller is responsible for any socket timeout.
    """
    buf = bytearray()
    while True:
        if len(buf) > max_bytes:
            raise ValueError("frame_too_large")
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("eof_before_newline")
        buf.extend(chunk)
        nl = buf.find(b"\n")
        if nl != -1:
            line = bytes(buf[:nl])
            return json.loads(line.decode("utf-8"))
