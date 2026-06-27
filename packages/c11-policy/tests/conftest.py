"""Shared fixtures: a real Cedar sidecar spawned + torn down per test, a real
SqliteAuditLog, and a small policy-authoring helper.
"""

from __future__ import annotations

import pytest
from antfarm_c02_spine import SqliteAuditLog
from antfarm_c11_policy import CedarPolicyClient, forbid, permit, start_policy_sidecar

# A small, representative policy set used across the matrix tests.
AUTH_POLICIES = "\n".join(
    [
        permit(
            principal="run-7",
            action="http_get",
            resource="external_api",
            policy_id="allow_get",
        ),
        forbid(action="http_delete", policy_id="forbid_delete"),
    ]
)

# Escalation: an irreversible POST must go to review (block-by-default ESCALATE).
ESCALATION_POLICIES = permit(
    action="http_post",
    resource="external_api",
    when="context.irreversible == true",
    policy_id="esc_irreversible_post",
)


@pytest.fixture
def sidecar():
    """Spawn the real Cedar sidecar process; guarantee teardown even on failure."""
    handle = start_policy_sidecar(AUTH_POLICIES, ESCALATION_POLICIES)
    try:
        yield handle
    finally:
        handle.shutdown()


@pytest.fixture
def audit(tmp_path):
    """A real hash-chained SQLite audit log on a unique per-test path."""
    log = SqliteAuditLog(str(tmp_path / "audit.db"))
    try:
        yield log
    finally:
        log.close()


@pytest.fixture
def client(sidecar, audit):
    return CedarPolicyClient(sidecar.socket_path, audit, timeout_s=1.0)
