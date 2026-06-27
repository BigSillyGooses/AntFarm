"""Shared fixtures for C3.2 — a REAL Cedar-backed EscalationGate, torn down per test.

Each fixture spawns its own sidecar process on a unique per-test socket dir and
guarantees teardown even on failure (no leaked Cedar processes / sockets).
"""

from __future__ import annotations

import itertools

import pytest
from antfarm_c32_escalation import EscalationGate
from antfarm_core import RiskAttributes


@pytest.fixture
def gate():
    """The C3.2 gate over a real Cedar sidecar loaded with ESCALATION_POLICIES."""
    g = EscalationGate.start()
    try:
        yield g
    finally:
        g.shutdown()


def all_risk_attributes() -> list[RiskAttributes]:
    """The full 2^4 synthetic matrix of deterministic risk-leg combinations."""
    legs = ("irreversible", "untrusted_input", "sensitive_access", "external_state_change")
    out = []
    for combo in itertools.product((False, True), repeat=len(legs)):
        out.append(RiskAttributes(**dict(zip(legs, combo, strict=True))))
    return out


@pytest.fixture
def risk_matrix() -> list[RiskAttributes]:
    """The full 2^4 synthetic risk matrix, as a fixture (tests dir isn't on sys.path)."""
    return all_risk_attributes()
