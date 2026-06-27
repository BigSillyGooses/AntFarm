"""Public surface for C4.1 — the agent-side capability client + the broker launcher.

``CapabilityClient`` is the agent-side handle. It is deliberately ANAEMIC: it holds only
a *socket path* and a *timeout*. It has **no** signing key, **no** mint method, and no
handle to the broker's policy or spent-jti state — those live exclusively inside the
out-of-process broker sidecar. The agent can therefore neither forge nor widen a token: it
can only *request* issuance and *hold* whatever the broker grants, and ask the broker to
*verify*. Any attempt to mutate a held token's scope and present it is caught broker-side
by the MAC check.

Fail-closed: any socket timeout / OSError / parse error / malformed frame / ``ERROR``
disposition becomes a denied issuance (``None``) or a failed verification (``False``).
"""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Any

from antfarm_core import AgentIdentity, CapabilityToken

from .wire import (
    DISP_GRANT,
    DISP_OK,
    OP_ISSUE,
    OP_VERIFY,
    encode,
    read_frame,
)


class CapabilityClient:
    """Agent-side ``CapabilityBroker``: a thin UDS client over the broker sidecar.

    Implements the :class:`antfarm_core.CapabilityBroker` protocol (``issue`` / ``verify``)
    by round-tripping to the sidecar. Exposes NO key and NO local minting: there is no
    attribute or method on this object from which a token could be signed or widened.
    """

    def __init__(self, socket_path: str, timeout_s: float = 1.0) -> None:
        self._socket_path = socket_path
        self._timeout_s = timeout_s

    def issue(
        self,
        identity: AgentIdentity,
        purpose: str,
        action: str,
        resource: str,
        ttl_s: float,
    ) -> CapabilityToken | None:
        """Request issuance over the UDS. Deny-by-default; fail-closed on any error."""
        try:
            response = self._round_trip(
                {
                    "op": OP_ISSUE,
                    "identity": identity.model_dump(),
                    "purpose": purpose,
                    "action": action,
                    "resource": resource,
                    "ttl_s": ttl_s,
                }
            )
        except (OSError, ValueError, ConnectionError, json.JSONDecodeError):
            return None
        if response.get("disposition") != DISP_GRANT:
            return None
        tok = response.get("token")
        if not isinstance(tok, dict):
            return None
        try:
            return CapabilityToken(**tok)
        except Exception:  # noqa: BLE001 — malformed grant -> fail closed
            return None

    def verify(self, token: CapabilityToken, action: str, resource: str, now: float) -> bool:
        """Ask the broker to verify. Fail-closed (``False``) on any error."""
        try:
            response = self._round_trip(
                {
                    "op": OP_VERIFY,
                    "token": token.model_dump(),
                    "action": action,
                    "resource": resource,
                    "now": now,
                }
            )
        except (OSError, ValueError, ConnectionError, json.JSONDecodeError):
            return False
        return response.get("disposition") == DISP_OK

    # -- internals ---------------------------------------------------------------

    def _round_trip(self, payload: dict[str, Any]) -> dict[str, Any]:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self._timeout_s)
        try:
            sock.connect(self._socket_path)
            sock.sendall(encode(payload))
            return read_frame(sock)
        finally:
            sock.close()


@dataclass
class BrokerHandle:
    """Handle returned by :func:`start_capability_broker`. Carries the socket path and a
    ``shutdown()`` that terminates the child process and removes its private dir."""

    socket_path: str
    _proc: subprocess.Popen
    _dir: str

    def client(self, timeout_s: float = 1.0) -> CapabilityClient:
        """Convenience: an agent-side client bound to this broker's socket."""
        return CapabilityClient(self.socket_path, timeout_s=timeout_s)

    def shutdown(self, timeout_s: float = 5.0) -> None:
        """Terminate the broker process and clean up its socket dir (idempotent)."""
        proc = self._proc
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=timeout_s)
        try:
            sp = self.socket_path
            if os.path.exists(sp):
                os.unlink(sp)
        except OSError:
            pass
        try:
            os.rmdir(self._dir)
        except OSError:
            pass


def start_capability_broker(
    policy: list[dict[str, Any]],
    *,
    socket_dir: str | None = None,
    ready_timeout_s: float = 10.0,
    python_executable: str | None = None,
) -> BrokerHandle:
    """Spawn the broker sidecar as a separate OS process and wait until it is listening.

    Creates a ``0700`` private directory, binds the socket inside it, and blocks until the
    child signals readiness over an inherited pipe. The HMAC key is generated *inside* the
    child and never crosses this boundary. ``policy`` is a list of permitted
    ``{"agent_id","action","resource"}`` triples (deny-by-default).
    """
    base = tempfile.mkdtemp(prefix="c41_broker_", dir=socket_dir)
    os.chmod(base, stat.S_IRWXU)  # 0700
    socket_path = os.path.join(base, "broker.sock")

    read_fd, write_fd = os.pipe()
    config = {
        "socket_path": socket_path,
        "policy": policy,
        "ready_fd": write_fd,
    }

    # Pass config via an inherited fd to avoid putting it on argv / disk.
    cfg_read, cfg_write = os.pipe()
    exe = python_executable or sys.executable
    proc = subprocess.Popen(
        [exe, "-m", "antfarm_c41_capability.broker", "--config-fd", str(cfg_read)],
        pass_fds=(read_fd, write_fd, cfg_read),  # noqa: S603 — fixed argv, no shell
        close_fds=True,
    )
    os.close(cfg_read)
    with os.fdopen(cfg_write, "w", encoding="utf-8") as fh:
        json.dump(config, fh)
    os.close(write_fd)  # parent's copy; child keeps its own to signal readiness

    handle = BrokerHandle(socket_path=socket_path, _proc=proc, _dir=base)
    try:
        _wait_ready(read_fd, proc, ready_timeout_s)
    except Exception:
        handle.shutdown()
        raise
    finally:
        try:
            os.close(read_fd)
        except OSError:
            pass
    return handle


def _wait_ready(read_fd: int, proc: subprocess.Popen, timeout_s: float) -> None:
    """Block until the child writes its readiness byte or dies / times out."""
    import select

    deadline_remaining = timeout_s
    while deadline_remaining > 0:
        r, _, _ = select.select([read_fd], [], [], min(0.1, deadline_remaining))
        if read_fd in r:
            data = os.read(read_fd, 1)
            if data:
                return
            raise RuntimeError("broker_closed_ready_pipe_before_signal")
        if proc.poll() is not None:
            raise RuntimeError(f"broker_exited_early:{proc.returncode}")
        deadline_remaining -= 0.1
    raise TimeoutError("broker_not_ready_within_timeout")
