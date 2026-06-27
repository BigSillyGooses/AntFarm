"""Over-scope / not-permitted -> issue returns None (deny-by-default)."""

from __future__ import annotations

import pytest
from antfarm_c41_capability import mint_identity

pytestmark = pytest.mark.unit


def test_not_permitted_action_denied(client, run7):
    # run-7 is not permitted http_delete on anything.
    assert client.issue(run7, purpose="x", action="http_delete", resource="external_api", ttl_s=30) is None


def test_not_permitted_resource_denied(client, run7):
    # run-7 may http_get external_api, but NOT internal_db.
    assert client.issue(run7, purpose="x", action="http_get", resource="internal_db", ttl_s=30) is None


def test_unknown_identity_denied(client):
    stranger = mint_identity("run-666")
    assert client.issue(stranger, purpose="x", action="read", resource="kv:public", ttl_s=30) is None


def test_cross_agent_grant_denied(client, run9):
    # run-9 may only read kv:public; it may NOT http_get external_api (that is run-7's grant).
    assert client.issue(run9, purpose="x", action="http_get", resource="external_api", ttl_s=30) is None
    # But its own grant works.
    assert client.issue(run9, purpose="x", action="read", resource="kv:public", ttl_s=30) is not None


def test_nonpositive_ttl_denied(client, run7):
    assert client.issue(run7, purpose="x", action="http_get", resource="external_api", ttl_s=0) is None
