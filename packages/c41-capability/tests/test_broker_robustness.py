"""Regression: a single malformed/EOF/oversized frame must NOT crash the broker.

The sole capability signer used to reference a possibly-unbound ``request`` after the
except block, so a bad frame raised ``UnboundLocalError`` that escaped the accept loop and
killed the process — bricking every later tool call. ``_handle_conn`` must instead emit a
fail-closed ERROR response and keep serving.
"""

from __future__ import annotations

import json

import pytest
from antfarm_c41_capability.broker import _BrokerState, _handle_conn
from antfarm_c41_capability.wire import DISP_ERROR

pytestmark = pytest.mark.unit


class _FakeConn:
    """A stand-in stream socket: yields preset chunks from recv, captures sendall."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = list(chunks)
        self.sent = bytearray()

    def recv(self, _n: int) -> bytes:
        return self._chunks.pop(0) if self._chunks else b""

    def sendall(self, b: bytes) -> None:
        self.sent.extend(b)


def _response(conn: _FakeConn) -> dict:
    return json.loads(conn.sent.decode("utf-8").splitlines()[0])


def test_eof_before_newline_does_not_crash_and_replies_error():
    state = _BrokerState([])
    conn = _FakeConn([])  # immediate EOF -> read_frame raises ConnectionError
    _handle_conn(conn, state)  # must NOT raise
    resp = _response(conn)
    assert resp["disposition"] == DISP_ERROR
    assert resp["request_id"] is None  # request was never bound; no UnboundLocalError


def test_oversized_frame_does_not_crash_and_replies_error():
    state = _BrokerState([])
    # > 1 MiB with no newline -> read_frame raises ValueError("frame_too_large")
    conn = _FakeConn([b"x" * (1 << 20), b"x" * 4096])
    _handle_conn(conn, state)  # must NOT raise
    resp = _response(conn)
    assert resp["disposition"] == DISP_ERROR
    assert resp["request_id"] is None


def test_malformed_json_replies_error_without_crashing():
    state = _BrokerState([])
    conn = _FakeConn([b"{not json}\n"])
    _handle_conn(conn, state)
    resp = _response(conn)
    assert resp["disposition"] == DISP_ERROR
    assert resp["request_id"] is None
