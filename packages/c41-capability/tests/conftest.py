"""Shared fixtures: a REAL broker sidecar spawned + torn down per test (unique socket
dir + unique audit db), plus the canonical least-privilege policy used by the matrix.
"""

from __future__ import annotations

import pytest
from antfarm_c41_capability import mint_identity, start_capability_broker

# Least-privilege allow-list: run-7 may http_get external_api and read kv:public.
# run-9 may only read kv:public. Everything else is deny-by-default.
POLICY = [
    {"agent_id": "run-7", "action": "http_get", "resource": "external_api"},
    {"agent_id": "run-7", "action": "read", "resource": "kv:public"},
    {"agent_id": "run-9", "action": "read", "resource": "kv:public"},
]


@pytest.fixture
def broker(tmp_path):
    """Spawn the real broker sidecar process; guarantee teardown even on failure."""
    handle = start_capability_broker(POLICY, socket_dir=str(tmp_path))
    try:
        yield handle
    finally:
        handle.shutdown()


@pytest.fixture
def client(broker):
    return broker.client(timeout_s=2.0)


@pytest.fixture
def run7():
    return mint_identity("run-7")


@pytest.fixture
def run9():
    return mint_identity("run-9")
