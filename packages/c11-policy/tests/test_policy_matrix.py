"""Policy decision matrix against the REAL Cedar sidecar.

permit -> ALLOW; no matching permit -> DENY (deny-by-default); explicit forbid -> DENY;
escalation rule match -> ESCALATE (and .allowed is False).
"""

from __future__ import annotations

from antfarm_core import ActionRequest, Decision


def _req(request_id, action, ctx=None):
    return ActionRequest(
        request_id=request_id,
        principal="run-7",
        action=action,
        resource="external_api",
        context=ctx or {},
        trace_id="trace-matrix",
    )


def test_permit_rule_allows(client):
    d = client.authorize(_req("r1", "http_get"))
    assert d.decision == Decision.ALLOW
    assert d.allowed is True
    assert d.fail_closed is False
    assert "allow_get" in d.matched_policies


def test_no_matching_permit_is_deny_by_default(client):
    # http_post with a non-escalating context: no permit matches -> DENY.
    d = client.authorize(_req("r2", "http_post", {"irreversible": False}))
    assert d.decision == Decision.DENY
    assert d.allowed is False
    assert d.fail_closed is False
    assert d.matched_policies == []
    assert d.reason == "deny_by_default"


def test_unknown_action_is_deny_by_default(client):
    d = client.authorize(_req("r3", "totally_unknown_action"))
    assert d.decision == Decision.DENY
    assert d.fail_closed is False
    assert d.matched_policies == []


def test_explicit_forbid_is_deny(client):
    d = client.authorize(_req("r4", "http_delete"))
    assert d.decision == Decision.DENY
    assert d.allowed is False
    assert d.fail_closed is False
    assert "forbid_delete" in d.matched_policies
    assert d.reason == "explicit_forbid"


def test_escalation_rule_match_is_escalate(client):
    d = client.authorize(_req("r5", "http_post", {"irreversible": True}))
    assert d.decision == Decision.ESCALATE
    # ESCALATE blocks the effect — .allowed must be False.
    assert d.allowed is False
    assert d.fail_closed is False
    assert "esc_irreversible_post" in d.matched_policies


def test_escalation_takes_precedence_over_authorization(client, sidecar, audit):
    """If a rule both could-be-permitted and matches escalation, ESCALATE wins
    (two-pass order: escalation first)."""
    from antfarm_c11_policy import CedarPolicyClient, permit, start_policy_sidecar

    auth = permit(action="http_get", resource="external_api", policy_id="allow_any_get")
    esc = permit(action="http_get", resource="external_api", policy_id="esc_any_get")
    handle = start_policy_sidecar(auth, esc)
    try:
        c = CedarPolicyClient(handle.socket_path, audit, timeout_s=1.0)
        d = c.authorize(_req("r6", "http_get"))
        assert d.decision == Decision.ESCALATE
        assert "esc_any_get" in d.matched_policies
    finally:
        handle.shutdown()
