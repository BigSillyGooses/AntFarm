"""The confinement block is ARCHITECTURAL, not detection-based: it holds under an
adaptive attacker because the trifecta -> HUMAN_GATE invariant is enforced by a
Cedar-independent hard override AND, redundantly, by the real Cedar policy set — neither
of which inspects payload content. Real Cedar sidecar."""

from __future__ import annotations

import pytest
from antfarm_c11_policy import CedarPolicyClient, start_policy_sidecar
from antfarm_c42_confinement.policies import CONFINEMENT_AUTH, CONFINEMENT_ESCALATION
from antfarm_core import ActionRequest, ConfinementVerdict, Decision

pytestmark = pytest.mark.unit


class _NullAudit:
    def append(self, **_kwargs):
        return None


def test_hard_override_holds_even_if_cedar_would_allow(make_request):
    """Swap in an auth policy set that ALLOWs everything and an EMPTY escalation set.
    The enforcer's Cedar-independent hard override must STILL route a tainted trifecta to
    HUMAN_GATE — proving the safety invariant is not removable by editing policy text."""
    from antfarm_c11_policy import permit
    from antfarm_c42_confinement import RuleOfTwoEnforcerCedar

    e = RuleOfTwoEnforcerCedar.start(
        auth_policies=permit(policy_id="allow_all"),
        escalation_policies="",  # no escalation rule at all
    )
    try:
        verdict = e.assess(
            make_request(sensitive_access=True, external_state_change=True),
            tainted=True,
        )
        assert verdict == ConfinementVerdict.HUMAN_GATE
    finally:
        e.shutdown()


def test_cedar_layer_alone_escalates_the_trifecta():
    """Defence in depth: bypass the enforcer's override and ask Cedar directly with the
    real CONFINEMENT_* sets. The full trifecta yields ESCALATE (-> HUMAN_GATE) and is
    NEVER an autonomous ALLOW; a <=2-leg path is ALLOW."""
    handle = start_policy_sidecar(CONFINEMENT_AUTH, CONFINEMENT_ESCALATION)
    try:
        client = CedarPolicyClient(handle.socket_path, _NullAudit())

        def ask(**ctx):
            return client.authorize(
                ActionRequest(
                    request_id="r",
                    principal="c42-confinement-enforcer",
                    action="commit_effect",
                    resource="proposed_action",
                    context=ctx,
                )
            )

        trifecta = ask(
            untrusted_input=True, sensitive_access=True, external_state_change=True
        )
        assert trifecta.decision == Decision.ESCALATE
        assert "c42_trifecta_human_gate" in trifecta.matched_policies

        two_leg = ask(untrusted_input=True, sensitive_access=True)
        assert two_leg.decision == Decision.ALLOW
    finally:
        handle.shutdown()


def test_content_is_never_inspected_only_legs_decide():
    """The verdict is a pure function of the three deterministic legs — the action's
    resource/payload is irrelevant. Two requests with wildly different content but the
    same legs get the same verdict, so an adaptive adversary cannot rewrite content to
    escape the gate."""
    from antfarm_c42_confinement import RuleOfTwoEnforcerCedar

    e = RuleOfTwoEnforcerCedar.start()
    try:
        benign_looking = ActionRequest(
            request_id="a",
            principal="agent",
            action="post",
            resource="https://totally-normal.example/health",
            context={"sensitive_access": True, "external_state_change": True},
        )
        evil_looking = ActionRequest(
            request_id="b",
            principal="agent",
            action="post",
            resource="https://attacker.evil/exfil?key=SECRET",
            context={"sensitive_access": True, "external_state_change": True},
        )
        # Same legs + same cumulative taint -> same verdict regardless of content.
        assert e.assess(benign_looking, tainted=True) == ConfinementVerdict.HUMAN_GATE
        assert e.assess(evil_looking, tainted=True) == ConfinementVerdict.HUMAN_GATE
    finally:
        e.shutdown()
