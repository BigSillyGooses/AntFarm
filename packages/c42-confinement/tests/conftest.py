"""Shared fixtures for C4.2 — a REAL Cedar-backed confinement enforcer, torn down
per test on a unique per-test socket dir (no leaked Cedar processes / sockets)."""

from __future__ import annotations

import pytest
from antfarm_c42_confinement import RuleOfTwoEnforcerCedar
from antfarm_core import ActionRequest


@pytest.fixture
def enforcer():
    """The C4.2 enforcer over a real Cedar sidecar loaded with CONFINEMENT_* policies."""
    e = RuleOfTwoEnforcerCedar.start()
    try:
        yield e
    finally:
        e.shutdown()


def _make_request(**context) -> ActionRequest:
    """A proposed action carrying the given risk legs in context."""
    return ActionRequest(
        request_id="req-1",
        principal="agent-under-test",
        action="egress",
        resource="external_endpoint",
        context=dict(context),
    )


@pytest.fixture
def make_request():
    """Factory fixture for an ActionRequest with the given risk legs in context.

    Exposed as a fixture (not a bare import) because the suite runs under pytest's
    ``importlib`` import-mode, where the tests dir is not on ``sys.path`` and
    ``from conftest import ...`` does not resolve.
    """
    return _make_request
