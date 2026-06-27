"""Public surface for C1.1 — the agent-side policy client and the sidecar launcher.

``CedarPolicyClient`` is the ``antfarm_core.PolicyEngine`` implementation that lives in
the agent context. It is deliberately anaemic: it holds only a *socket path*, an
*AuditLog*, and a timeout. It has **no** handle to the policy set, the Cedar engine, or
the entity store — those live exclusively inside the out-of-process sidecar. The agent
therefore cannot read, widen, or mutate policy: it can only ask a question over a UDS
and receive a disposition.

Fail-closed: any socket timeout / OSError / parse error / malformed frame /
``ERROR`` disposition becomes ``PolicyDecision(DENY, reason="engine_error",
fail_closed=True)`` returned within the latency budget. Deny-by-default is enforced in
the sidecar; fail-closed is enforced here.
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

from antfarm_core import ActionRequest, AuditLog, Decision, PolicyDecision

from .cedar import action_request_to_cedar
from .wire import (
    DISP_ALLOW,
    DISP_DENY,
    DISP_ESCALATE,
    encode,
    read_frame,
)

_DISPOSITION_TO_DECISION = {
    DISP_ALLOW: Decision.ALLOW,
    DISP_DENY: Decision.DENY,
    DISP_ESCALATE: Decision.ESCALATE,
}


class CedarPolicyClient:
    """Agent-side ``PolicyEngine``: a thin UDS client over the policy sidecar.

    Args:
        socket_path: path to the sidecar's ``AF_UNIX`` socket.
        audit: an ``antfarm_core.AuditLog`` — one ``policy_decision`` record is emitted
            per ``authorize`` call (per disposition, including fail-closed denials).
        timeout_s: hard latency budget for the whole round-trip; on expiry -> DENY.

    The class intentionally exposes no method to read or set policies. The only public
    method is :meth:`authorize`.
    """

    def __init__(self, socket_path: str, audit: AuditLog, timeout_s: float = 1.0) -> None:
        self._socket_path = socket_path
        self._audit = audit
        self._timeout_s = timeout_s

    def authorize(self, request: ActionRequest) -> PolicyDecision:
        """Dispose of one ActionRequest via a UDS round-trip. Fail-closed on any error."""
        try:
            response = self._round_trip(request)
            decision = self._interpret(response)
        except (OSError, ValueError, ConnectionError, json.JSONDecodeError):
            # socket.timeout is a subclass of OSError; parse errors are ValueError.
            decision = PolicyDecision(
                decision=Decision.DENY,
                reason="engine_error",
                matched_policies=[],
                fail_closed=True,
            )
        self._emit(request, decision)
        return decision

    # -- internals ---------------------------------------------------------------

    def _round_trip(self, request: ActionRequest) -> dict[str, Any]:
        cedar_request = action_request_to_cedar(request)
        payload = encode(
            {"request_id": request.request_id, "cedar_request": cedar_request}
        )
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self._timeout_s)
        try:
            sock.connect(self._socket_path)
            sock.sendall(payload)
            return read_frame(sock)
        finally:
            sock.close()

    def _interpret(self, response: dict[str, Any]) -> PolicyDecision:
        disposition = response.get("disposition")
        decision = _DISPOSITION_TO_DECISION.get(disposition)
        if decision is None:
            # ERROR sentinel or any unrecognised/malformed disposition -> fail closed.
            return PolicyDecision(
                decision=Decision.DENY,
                reason="engine_error",
                matched_policies=[],
                fail_closed=True,
            )
        matched = response.get("matched_policies") or []
        if not isinstance(matched, list):
            raise ValueError("matched_policies_not_list")
        return PolicyDecision(
            decision=decision,
            reason=str(response.get("reason", disposition)),
            matched_policies=[str(m) for m in matched],
            fail_closed=False,
        )

    def _emit(self, request: ActionRequest, decision: PolicyDecision) -> None:
        self._audit.append(
            kind="policy_decision",
            actor="c11_policy_client",
            payload={
                "request_id": request.request_id,
                "principal": request.principal,
                "action": request.action,
                "resource": request.resource,
                "decision": decision.decision.value,
                "reason": decision.reason,
                "matched_policies": decision.matched_policies,
                "fail_closed": decision.fail_closed,
            },
            trace_id=request.trace_id,
        )


@dataclass
class SidecarHandle:
    """Handle returned by :func:`start_policy_sidecar`. Carries the socket path and a
    ``shutdown()`` that terminates the child process and removes its private dir."""

    socket_path: str
    _proc: subprocess.Popen
    _dir: str

    def shutdown(self, timeout_s: float = 5.0) -> None:
        """Terminate the sidecar process and clean up its socket dir (idempotent)."""
        proc = self._proc
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=timeout_s)
        # Best-effort removal of the private dir + socket.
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


def start_policy_sidecar(
    auth_policies: str,
    escalation_policies: str = "",
    entities: list[dict[str, Any]] | str | None = None,
    *,
    socket_dir: str | None = None,
    ready_timeout_s: float = 10.0,
    python_executable: str | None = None,
) -> SidecarHandle:
    """Spawn the policy sidecar as a separate OS process and wait until it is listening.

    Creates a ``0700`` private directory (under ``socket_dir`` or a fresh temp dir),
    binds the socket inside it, and blocks until the child signals readiness over an
    inherited pipe. Returns a :class:`SidecarHandle`.
    """
    base = tempfile.mkdtemp(prefix="c11_policy_", dir=socket_dir)
    os.chmod(base, stat.S_IRWXU)  # 0700
    socket_path = os.path.join(base, "policy.sock")

    # Readiness pipe: the child writes b"1" once the socket is listening.
    read_fd, write_fd = os.pipe()
    config = {
        "socket_path": socket_path,
        "auth_policies": auth_policies,
        "escalation_policies": escalation_policies or "",
        "entities": [] if entities is None else entities,
        "ready_fd": write_fd,
    }

    # Pass config via an inherited fd to avoid putting policy text on argv / disk.
    cfg_read, cfg_write = os.pipe()
    exe = python_executable or sys.executable
    proc = subprocess.Popen(
        [exe, "-m", "antfarm_c11_policy.sidecar", "--config-fd", str(cfg_read)],
        pass_fds=(read_fd, write_fd, cfg_read),  # noqa: S603 — fixed argv, no shell
        close_fds=True,
    )
    # Parent side: write config, then close parent copies of child-owned fds.
    os.close(cfg_read)
    with os.fdopen(cfg_write, "w", encoding="utf-8") as fh:
        json.dump(config, fh)
    os.close(write_fd)  # parent's copy; child keeps its own to signal readiness

    handle = SidecarHandle(socket_path=socket_path, _proc=proc, _dir=base)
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
            raise RuntimeError("sidecar_closed_ready_pipe_before_signal")
        if proc.poll() is not None:
            raise RuntimeError(f"sidecar_exited_early:{proc.returncode}")
        deadline_remaining -= 0.1
    raise TimeoutError("sidecar_not_ready_within_timeout")
