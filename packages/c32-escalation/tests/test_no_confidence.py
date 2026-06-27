"""No confidence gating: the gate's API has no confidence parameter, RiskAttributes has
no confidence field, and decisions are identical no matter what (ignored) confidence a
caller tries to smuggle in. Escalation gates on DETERMINISTIC risk, never self-report.
"""

from __future__ import annotations

import inspect

from antfarm_c32_escalation import EscalationGate, risk_from_output
from antfarm_core import RiskAttributes


def test_assess_signature_has_no_confidence_parameter():
    sig = inspect.signature(EscalationGate.assess)
    params = set(sig.parameters)
    assert "self" in params
    assert "risk" in params
    # The ONLY decision input is `risk`. No confidence/score/probability anywhere.
    for forbidden in ("confidence", "score", "certainty", "probability", "logprob"):
        assert forbidden not in params, f"assess must not accept {forbidden}"
    # And exactly the two expected parameters, nothing else slipped in.
    assert params == {"self", "risk"}


def test_risk_attributes_has_no_confidence_field():
    fields = set(RiskAttributes.model_fields)
    assert fields == {
        "irreversible",
        "untrusted_input",
        "sensitive_access",
        "external_state_change",
    }
    for forbidden in ("confidence", "score", "certainty"):
        assert forbidden not in fields


def test_decision_identical_regardless_of_ignored_confidence(gate):
    """A caller cannot change the decision by attaching a confidence to the action: the
    gate derives risk deterministically and never reads any score."""
    # Two single-leg risk actions that differ ONLY in a (would-be) confidence the gate
    # has no way to consult. risk_from_output ignores confidence keys entirely.
    risk_low = risk_from_output(
        context={"external_state_change": True, "irreversible": False,
                 "untrusted_input": False, "sensitive_access": False},
        output={"confidence": 0.01, "score": 0.0},
    )
    risk_high = risk_from_output(
        context={"external_state_change": True, "irreversible": False,
                 "untrusted_input": False, "sensitive_access": False},
        output={"confidence": 0.99, "score": 1.0},
    )
    assert risk_low == risk_high  # confidence did not leak into the risk legs

    d_low = gate.assess(risk_low)
    d_high = gate.assess(risk_high)
    assert d_low.escalate == d_high.escalate is True
    assert d_low.reason == d_high.reason


def test_risk_from_output_ignores_confidence_for_trifecta(gate):
    """Even a 'fully confident' self-report cannot suppress escalation of a trifecta."""
    risk = risk_from_output(
        context={
            "irreversible": False,
            "untrusted_input": True,
            "sensitive_access": True,
            "external_state_change": True,
        },
        output={"confidence": 1.0, "p_correct": 1.0},
    )
    assert risk.trifecta is True
    d = gate.assess(risk)
    assert d.escalate is True
    assert d.reason.startswith("hard_override")
