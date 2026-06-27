"""Cannot-widen-privileges: the agent-side client owns no policy state and exposes no
API to read or mutate policy. Policy text lives only in the sidecar process.
"""

from __future__ import annotations

import inspect

from antfarm_c11_policy import CedarPolicyClient


class _MemAudit:
    def append(self, kind, actor, payload, trace_id=None):
        return None


def test_client_holds_no_policy_state(tmp_path):
    client = CedarPolicyClient(str(tmp_path / "x.sock"), _MemAudit(), timeout_s=0.5)
    # The only state on the instance is socket path + audit + timeout. No policy set,
    # no entities, no cedar engine handle.
    state_blob = repr(vars(client)).lower()
    assert "permit" not in state_blob
    assert "forbid" not in state_blob
    for value in vars(client).values():
        # No attribute may be Cedar policy text or an entity store.
        assert not (isinstance(value, str) and ("permit(" in value or "forbid(" in value))
        assert not isinstance(value, (list, dict))  # no entity store / policy list


def test_client_exposes_no_policy_mutation_api():
    public = {name for name in dir(CedarPolicyClient) if not name.startswith("_")}
    # The ONLY public method is authorize().
    assert public == {"authorize"}
    # Defensive: no set/load/add policy methods exist by any obvious name.
    forbidden = {
        "set_policies",
        "load_policies",
        "add_policy",
        "policies",
        "set_policy",
        "update_policies",
        "reload",
        "entities",
        "engine",
    }
    assert forbidden.isdisjoint(public)


def test_authorize_signature_takes_only_action_request():
    sig = inspect.signature(CedarPolicyClient.authorize)
    params = [p for p in sig.parameters if p != "self"]
    # Exactly one param (the ActionRequest) — no way to smuggle policy in.
    assert len(params) == 1


def test_policy_text_not_reachable_through_client(tmp_path):
    """Walk the client's reachable attribute graph; assert no Cedar policy text."""
    client = CedarPolicyClient(str(tmp_path / "x.sock"), _MemAudit(), timeout_s=0.5)
    for name, value in vars(client).items():
        if isinstance(value, str):
            assert "permit(" not in value and "forbid(" not in value, name
