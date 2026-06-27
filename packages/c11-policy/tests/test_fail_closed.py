"""Fail-closed adversary tests: the client must DENY (fail_closed=True) within ~timeout
when the sidecar is slow / killed / unreachable / returns garbage. These exercise the
REAL failure paths, not happy-path.
"""

from __future__ import annotations

import os
import socket
import threading
import time

from antfarm_c11_policy import CedarPolicyClient
from antfarm_core import ActionRequest, Decision


def _req(rid="fc"):
    return ActionRequest(
        request_id=rid,
        principal="run-7",
        action="http_get",
        resource="external_api",
        trace_id="trace-fc",
    )


class _MemAudit:
    """Minimal in-test AuditLog rig (mock allowed only in tests)."""

    def __init__(self):
        self.records = []

    def append(self, kind, actor, payload, trace_id=None):
        self.records.append({"kind": kind, "payload": payload, "trace_id": trace_id})
        return None


def test_unreachable_socket_fails_closed(tmp_path):
    audit = _MemAudit()
    missing = str(tmp_path / "nope.sock")  # nothing listening
    client = CedarPolicyClient(missing, audit, timeout_s=0.5)
    t0 = time.monotonic()
    d = client.authorize(_req())
    elapsed = time.monotonic() - t0
    assert d.decision == Decision.DENY
    assert d.fail_closed is True
    assert d.reason == "engine_error"
    assert elapsed < 1.0
    # Even a fail-closed denial is audited.
    assert audit.records and audit.records[-1]["payload"]["fail_closed"] is True


def test_slow_sidecar_times_out_and_fails_closed(tmp_path):
    """A server that accepts but never replies -> client must DENY within ~timeout."""
    audit = _MemAudit()
    sock_path = str(tmp_path / "slow.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    srv.listen(1)
    stop = threading.Event()

    def accept_and_stall():
        srv.settimeout(2.0)
        try:
            conn, _ = srv.accept()
            # Read the request but never answer; hold until test releases.
            conn.recv(4096)
            stop.wait(2.0)
            conn.close()
        except OSError:
            pass

    th = threading.Thread(target=accept_and_stall, daemon=True)
    th.start()
    try:
        client = CedarPolicyClient(sock_path, audit, timeout_s=0.5)
        t0 = time.monotonic()
        d = client.authorize(_req())
        elapsed = time.monotonic() - t0
        assert d.decision == Decision.DENY
        assert d.fail_closed is True
        assert elapsed < 1.5  # ~timeout, not 2s stall
    finally:
        stop.set()
        srv.close()
        th.join(timeout=2.0)
        if os.path.exists(sock_path):
            os.unlink(sock_path)


def test_killed_sidecar_fails_closed(sidecar, tmp_path):
    """Spawn the real sidecar, kill its process, then authorize -> DENY fail-closed."""
    audit = _MemAudit()
    client = CedarPolicyClient(sidecar.socket_path, audit, timeout_s=0.5)
    # Sanity: it works before the kill.
    assert client.authorize(_req("before")).decision == Decision.ALLOW
    sidecar.shutdown()  # terminate the process + remove the socket
    d = client.authorize(_req("after"))
    assert d.decision == Decision.DENY
    assert d.fail_closed is True


def test_malformed_response_fails_closed(tmp_path):
    """A server that sends garbage / an unknown disposition -> DENY fail-closed."""
    audit = _MemAudit()
    sock_path = str(tmp_path / "garbage.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    srv.listen(1)

    def serve_garbage():
        srv.settimeout(2.0)
        try:
            conn, _ = srv.accept()
            conn.recv(4096)
            conn.sendall(b"this is not json\n")
            conn.close()
        except OSError:
            pass

    th = threading.Thread(target=serve_garbage, daemon=True)
    th.start()
    try:
        client = CedarPolicyClient(sock_path, audit, timeout_s=0.5)
        d = client.authorize(_req())
        assert d.decision == Decision.DENY
        assert d.fail_closed is True
    finally:
        srv.close()
        th.join(timeout=2.0)
        if os.path.exists(sock_path):
            os.unlink(sock_path)


def test_unknown_disposition_fails_closed(tmp_path):
    """A well-formed JSON frame with an unrecognised disposition -> DENY fail-closed."""
    audit = _MemAudit()
    sock_path = str(tmp_path / "weird.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    srv.listen(1)

    def serve_weird():
        srv.settimeout(2.0)
        try:
            conn, _ = srv.accept()
            conn.recv(4096)
            conn.sendall(b'{"disposition":"MAYBE","matched_policies":[]}\n')
            conn.close()
        except OSError:
            pass

    th = threading.Thread(target=serve_weird, daemon=True)
    th.start()
    try:
        client = CedarPolicyClient(sock_path, audit, timeout_s=0.5)
        d = client.authorize(_req())
        assert d.decision == Decision.DENY
        assert d.fail_closed is True
    finally:
        srv.close()
        th.join(timeout=2.0)
        if os.path.exists(sock_path):
            os.unlink(sock_path)
