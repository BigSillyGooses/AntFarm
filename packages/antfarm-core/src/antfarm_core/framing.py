"""Shared UDS frame protocol: one newline-terminated JSON object per message.

Both security sidecars (C1.1 policy, C4.1 capability) speak the same tiny wire: a request
or response is a single compact-JSON object terminated by ``\\n``. The encode/read pair
lived duplicated byte-for-byte in each compartment's ``wire.py``; a hardening fix to the
framing reader (e.g. the oversize guard or a partial-read bug) applied to one would have
silently left the other vulnerable. It lives here so both import the SAME implementation
and cannot drift. Each compartment keeps its own opcode/disposition constants.
"""

from __future__ import annotations

import json
from typing import Any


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
