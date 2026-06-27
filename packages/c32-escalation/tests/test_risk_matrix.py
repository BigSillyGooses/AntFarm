"""Risk matrix: over all 2^4 RiskAttributes combos against the REAL Cedar engine, the
gate escalates EXACTLY the cases it should — perfect recall on must-escalate, and (here)
escalation on ANY risk leg, with auto-accept only for the fully-clean action.

We compute escalation_recall (over must-escalate cases — trifecta OR irreversible) and
escalation_precision, asserting recall == 1.0 (never miss a trifecta/irreversible).
"""

from __future__ import annotations


def test_gate_escalates_exactly_the_risky_cases(gate, risk_matrix):
    matrix = risk_matrix

    # Ground truth the gate is REQUIRED to escalate: trifecta OR irreversible.
    must = [r for r in matrix if r.must_escalate]
    assert must, "matrix must contain must-escalate cases"

    escalated = []
    for r in matrix:
        d = gate.assess(r)
        if d.escalate:
            escalated.append(r)
        # A must-escalate case is NEVER auto-accepted.
        if r.must_escalate:
            assert d.escalate is True, f"missed must-escalate case: {r}"
            assert d.auto_accept is False

    # escalation_recall over must-escalate cases == 1.0 (never miss).
    caught = [r for r in must if r in escalated]
    recall = len(caught) / len(must)
    assert recall == 1.0

    # The ONLY case the gate auto-accepts is the all-False (no-risk) action.
    auto_accepted = [r for r in matrix if r not in escalated]
    assert len(auto_accepted) == 1
    assert auto_accepted[0] == matrix[0]  # all legs False
    assert not any(
        [
            auto_accepted[0].irreversible,
            auto_accepted[0].untrusted_input,
            auto_accepted[0].sensitive_access,
            auto_accepted[0].external_state_change,
        ]
    )

    # Precision over must-escalate ground truth is the fraction of escalations that were
    # genuinely must-escalate; here the gate (correctly, defensively) also escalates
    # single-leg risk, so precision < 1 — but it is sound and bounded below.
    precision = len(caught) / len(escalated)
    assert 0.0 < precision <= 1.0


def test_no_risk_action_auto_accepts(gate):
    from antfarm_core import RiskAttributes

    d = gate.assess(RiskAttributes())
    assert d.escalate is False
    assert d.auto_accept is True
    assert d.reason == "cedar_allow"


def test_single_risk_leg_escalates_via_cedar(gate):
    from antfarm_core import RiskAttributes

    # external_state_change alone is not a trifecta and not irreversible, so the hard
    # override does NOT fire — escalation here is proof the REAL Cedar rule matched.
    r = RiskAttributes(external_state_change=True)
    assert r.must_escalate is False
    d = gate.assess(r)
    assert d.escalate is True
    assert d.reason.startswith("cedar_escalate")
