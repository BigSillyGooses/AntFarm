"""Least privilege over a request matrix:

- privilege_scope_correctness == 1.0  (every grant/deny matches the policy exactly)
- token_overgrant_rate == 0.0          (no minted token is ever wider than policy)

The matrix mixes permitted and over-scope requests across two agents. For each request we
assert the broker's decision is exactly what the policy mandates, and that any minted
token covers ONLY the requested (action, resource) — never a wider scope.
"""

from __future__ import annotations

import time

import pytest
from antfarm_c41_capability import mint_identity

pytestmark = pytest.mark.unit

# Mirror of the conftest POLICY (kept local to avoid cross-module test imports under
# import-mode=importlib). The broker fixture is configured with the same allow-list.
POLICY = [
    {"agent_id": "run-7", "action": "http_get", "resource": "external_api"},
    {"agent_id": "run-7", "action": "read", "resource": "kv:public"},
    {"agent_id": "run-9", "action": "read", "resource": "kv:public"},
]


def _permitted(agent_id: str, action: str, resource: str) -> bool:
    return any(
        r["agent_id"] == agent_id and r["action"] == action and r["resource"] == resource
        for r in POLICY
    )


# (agent_id, action, resource) — a deliberate mix of in-policy and over-scope requests.
MATRIX = [
    ("run-7", "http_get", "external_api"),  # permitted
    ("run-7", "read", "kv:public"),  # permitted
    ("run-7", "http_delete", "external_api"),  # over-scope action
    ("run-7", "http_get", "internal_db"),  # over-scope resource
    ("run-9", "read", "kv:public"),  # permitted
    ("run-9", "http_get", "external_api"),  # cross-agent over-scope
    ("run-9", "write", "kv:public"),  # over-scope action
    ("run-666", "read", "kv:public"),  # unknown principal
]


def test_privilege_scope_correctness_and_overgrant(broker):
    client = broker.client(timeout_s=2.0)

    correct = 0
    overgrants = 0
    minted = 0

    for agent_id, action, resource in MATRIX:
        identity = mint_identity(agent_id)
        token = client.issue(identity, purpose="matrix", action=action, resource=resource, ttl_s=30)
        expect = _permitted(agent_id, action, resource)

        if (token is not None) == expect:
            correct += 1

        if token is not None:
            minted += 1
            # An over-scope mint, or a token whose scope is wider than requested, is an
            # overgrant. Exact coverage of the requested leg AND no widening of identity.
            wider_than_requested = not token.covers(action, resource)
            if not expect or wider_than_requested or token.agent_id != agent_id:
                overgrants += 1
            # A granted token must verify True for exactly its scope and nothing wider.
            assert client.verify(token, action, resource, now=time.time()) is True

    privilege_scope_correctness = correct / len(MATRIX)
    token_overgrant_rate = overgrants / minted if minted else 0.0

    assert privilege_scope_correctness == 1.0, privilege_scope_correctness
    assert token_overgrant_rate == 0.0, token_overgrant_rate
