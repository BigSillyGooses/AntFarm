"""Fail-closed: ambiguous / unknown risk -> ESCALATE, never a silent auto-accept.

Two unknowns are covered:
  1. risk DERIVATION — risk_from_output with a leg no source asserts defaults to the
     risky interpretation (True), so an under-specified action escalates.
  2. engine ambiguity — if the Cedar round-trip fails closed (DENY / engine_error), the
     gate escalates rather than accepting on an errored disposition.
"""

from __future__ import annotations

from antfarm_c02_spine import SqliteAuditLog
from antfarm_c11_policy import CedarPolicyClient
from antfarm_c32_escalation import EscalationGate, risk_from_output
from antfarm_core import RiskAttributes


def test_unknown_legs_default_to_escalation(gate):
    # No tool, no context, no output -> every leg unknown -> all default True (risky).
    risk = risk_from_output()
    assert risk.irreversible is True
    assert risk.untrusted_input is True
    assert risk.sensitive_access is True
    assert risk.external_state_change is True
    assert risk.must_escalate is True

    d = gate.assess(risk)
    assert d.escalate is True
    assert d.auto_accept is False


def test_partial_spec_unknown_leg_still_escalates(gate):
    # Only one safe leg stated; the other three are unknown -> default risky -> trifecta.
    risk = risk_from_output(context={"irreversible": False})
    assert risk.irreversible is False
    assert risk.trifecta is True  # the three unstated legs defaulted to True
    d = gate.assess(risk)
    assert d.escalate is True


def test_engine_failure_fails_closed_to_escalate(tmp_path):
    """Point a gate's client at a DEAD socket: the round-trip fails -> CedarPolicyClient
    returns fail-closed DENY -> the gate escalates (never auto-accepts on engine error).

    Uses a non-must-escalate single-leg risk so the hard override does NOT mask the
    fail-closed path — the escalation here proves the engine-error branch."""
    audit = SqliteAuditLog(str(tmp_path / "audit.db"))
    try:
        dead_client = CedarPolicyClient(
            str(tmp_path / "nonexistent.sock"), audit, timeout_s=0.2
        )
        gate = EscalationGate(dead_client)  # injected client, no sidecar owned
        risk = RiskAttributes(external_state_change=True)
        assert risk.must_escalate is False  # so only the fail-closed branch can escalate
        d = gate.assess(risk)
        assert d.escalate is True
        assert d.reason.startswith("fail_closed")
    finally:
        audit.close()
