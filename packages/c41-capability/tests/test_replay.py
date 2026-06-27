"""Single-use jti: the same token verified twice -> the second is rejected (replay)."""

from __future__ import annotations

import time

import pytest

pytestmark = pytest.mark.unit


def test_replay_rejected(client, run7):
    token = client.issue(run7, purpose="x", action="http_get", resource="external_api", ttl_s=60)
    assert token is not None
    # First use within scope + TTL succeeds and SPENDS the jti.
    assert client.verify(token, "http_get", "external_api", now=time.time()) is True
    # Second use of the same jti -> replay -> rejected.
    assert client.verify(token, "http_get", "external_api", now=time.time()) is False


def test_distinct_jti_per_issue(client, run7):
    a = client.issue(run7, purpose="x", action="read", resource="kv:public", ttl_s=60)
    b = client.issue(run7, purpose="x", action="read", resource="kv:public", ttl_s=60)
    assert a is not None and b is not None
    # Broker-assigned jtis are distinct, so re-issuing is not a replay.
    assert a.token_id != b.token_id
    assert client.verify(a, "read", "kv:public", now=time.time()) is True
    assert client.verify(b, "read", "kv:public", now=time.time()) is True
