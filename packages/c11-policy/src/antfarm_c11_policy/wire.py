"""UDS wire protocol shared by the agent-side client and the sidecar process.

One request = one newline-terminated JSON object; one response = one newline-terminated
JSON object. Newline framing keeps the reader simple (read until ``\\n``) and lets the
client enforce a single read deadline. Kept deliberately tiny — the only payload the
agent may send is an opaque ActionRequest; it can never send policy text.
"""

from __future__ import annotations

import json
from typing import Any

# Response disposition strings — mirror antfarm_core.Decision values plus an error
# sentinel the client maps to a fail-closed DENY.
DISP_ALLOW = "ALLOW"
DISP_DENY = "DENY"
DISP_ESCALATE = "ESCALATE"
DISP_ERROR = "ERROR"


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
