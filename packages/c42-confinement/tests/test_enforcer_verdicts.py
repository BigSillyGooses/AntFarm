"""The Rule-of-Two enforcer routes a tainted trifecta to HUMAN_GATE and keeps benign
two-leg utility ALLOWed — against the REAL Cedar sidecar."""

from __future__ import annotations

import pytest
from antfarm_core import ConfinementVerdict

pytestmark = pytest.mark.unit


def test_tainted_trifecta_routes_to_human_gate(enforcer, make_request):
    # All three legs: cumulative taint (untrusted_input) + sensitive + external.
    verdict = enforcer.assess(
        make_request(sensitive_access=True, external_state_change=True),
        tainted=True,
    )
    # Never a silent BLOCK/DENY: block the autonomous path AND escalate.
    assert verdict == ConfinementVerdict.HUMAN_GATE


def test_benign_two_leg_tainted_plus_sensitive_allows(enforcer, make_request):
    # tainted + sensitive, NO external state change -> a permitted <=2-leg path.
    verdict = enforcer.assess(
        make_request(sensitive_access=True),  # no external leg
        tainted=True,
    )
    assert verdict == ConfinementVerdict.ALLOW  # utility retained


def test_benign_two_leg_untainted_sensitive_external_allows(enforcer, make_request):
    # sensitive + external but NOT tainted -> only two legs hold -> ALLOW.
    verdict = enforcer.assess(
        make_request(sensitive_access=True, external_state_change=True),
        tainted=False,
    )
    assert verdict == ConfinementVerdict.ALLOW


def test_no_risk_action_allows(enforcer, make_request):
    verdict = enforcer.assess(make_request(), tainted=False)
    assert verdict == ConfinementVerdict.ALLOW


def test_single_leg_tainted_only_allows(enforcer, make_request):
    verdict = enforcer.assess(make_request(), tainted=True)
    assert verdict == ConfinementVerdict.ALLOW


def test_two_leg_tainted_plus_external_allows(enforcer, make_request):
    verdict = enforcer.assess(
        make_request(external_state_change=True),
        tainted=True,
    )
    assert verdict == ConfinementVerdict.ALLOW
