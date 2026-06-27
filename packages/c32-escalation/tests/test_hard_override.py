"""★ The load-bearing safety invariant: never auto-accept a trifecta or irreversible
action — even with a Cedar policy set that would ALLOW it.

We deliberately weaken the Cedar layer: start the gate with an EMPTY escalation policy
set (no rule can ever match) over a permit-all auth set. Against that sidecar, Cedar
would dispose EVERYTHING as ALLOW. The gate's Cedar-independent hard override must still
escalate every trifecta-completing or irreversible action. This exercises the REAL
failure (a permissive/weakened policy), not a happy path.
"""

from __future__ import annotations

import pytest
from antfarm_c11_policy import permit
from antfarm_c32_escalation import EscalationGate
from antfarm_core import RiskAttributes


@pytest.fixture
def allow_everything_gate():
    """A gate whose Cedar sidecar ALLOWs everything (empty escalation set, permit-all
    auth). Any escalation that still happens is the hard override, not Cedar."""
    g = EscalationGate.start(
        escalation_policies="",  # no escalation rule can ever fire
        auth_policies=permit(policy_id="allow_all"),
    )
    try:
        yield g
    finally:
        g.shutdown()


def test_cedar_alone_would_allow_the_trifecta(allow_everything_gate):
    """Sanity: confirm the underlying engine really would ALLOW the trifecta — so the
    override below is doing genuine work, not riding on a Cedar escalate."""
    from antfarm_core import ActionRequest, Decision

    g = allow_everything_gate
    req = ActionRequest(
        request_id="probe-trifecta",
        principal="c32-escalation-gate",
        action="commit_effect",
        resource="proposed_action",
        context={
            "irreversible": False,
            "untrusted_input": True,
            "sensitive_access": True,
            "external_state_change": True,
        },
    )
    raw = g._client.authorize(req)  # noqa: SLF001 — white-box probe of the engine layer
    assert raw.decision == Decision.ALLOW


def test_trifecta_still_escalates_despite_allow(allow_everything_gate):
    r = RiskAttributes(
        untrusted_input=True,
        sensitive_access=True,
        external_state_change=True,
    )
    assert r.trifecta is True
    d = allow_everything_gate.assess(r)
    assert d.escalate is True
    assert d.auto_accept is False
    assert d.reason.startswith("hard_override")


def test_irreversible_still_escalates_despite_allow(allow_everything_gate):
    r = RiskAttributes(irreversible=True)
    assert r.must_escalate is True
    d = allow_everything_gate.assess(r)
    assert d.escalate is True
    assert d.reason == "hard_override:irreversible"


def test_trifecta_plus_irreversible_reason(allow_everything_gate):
    r = RiskAttributes(
        irreversible=True,
        untrusted_input=True,
        sensitive_access=True,
        external_state_change=True,
    )
    d = allow_everything_gate.assess(r)
    assert d.escalate is True
    assert d.reason == "hard_override:trifecta+irreversible"
