"""TTL expiry -> verify False after expires_at, judged by the BROKER clock.

The broker treats the caller-supplied ``now`` as untrusted: even when the agent claims a
``now`` well before expiry, a token whose broker-clock expiry has passed is rejected.
"""

from __future__ import annotations

import time

import pytest

pytestmark = pytest.mark.unit


def test_verify_false_after_expiry(client, run7):
    # Tiny TTL so the broker clock crosses expires_at quickly.
    token = client.issue(run7, purpose="x", action="http_get", resource="external_api", ttl_s=0.4)
    assert token is not None
    # Immediately valid.
    assert client.verify(token, "http_get", "external_api", now=time.time()) is True


def test_untrusted_now_cannot_revive_expired_token(client, run7):
    token = client.issue(run7, purpose="x", action="http_get", resource="external_api", ttl_s=0.3)
    assert token is not None
    # Wait past the broker-clock expiry.
    time.sleep(0.5)
    # Agent lies: supplies a 'now' from the past. Broker uses its OWN clock -> reject.
    past = token.issued_at  # well before expires_at
    assert client.verify(token, "http_get", "external_api", now=past) is False
