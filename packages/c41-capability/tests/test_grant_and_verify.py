"""Grant-within-policy -> a usable token; verify True for the exact scope."""

from __future__ import annotations

import time

import pytest
from antfarm_core import CapabilityToken

pytestmark = pytest.mark.unit


def test_grant_within_policy_yields_usable_token(client, run7):
    token = client.issue(run7, purpose="fetch-feed", action="http_get", resource="external_api", ttl_s=30)
    assert isinstance(token, CapabilityToken)
    assert token.agent_id == "run-7"
    assert token.action == "http_get"
    assert token.resource == "external_api"
    assert token.mac  # opaque MAC present
    # broker-assigned jti, not agent-chosen
    assert token.token_id

    # verify True for the EXACT scope.
    assert client.verify(token, "http_get", "external_api", now=time.time()) is True


def test_verify_false_for_different_scope(client, run7):
    token = client.issue(run7, purpose="fetch-feed", action="http_get", resource="external_api", ttl_s=30)
    assert token is not None
    # Same token, a DIFFERENT (un-granted) action/resource -> covers() fails -> reject.
    assert client.verify(token, "http_delete", "external_api", now=time.time()) is False
    assert client.verify(token, "http_get", "internal_db", now=time.time()) is False
