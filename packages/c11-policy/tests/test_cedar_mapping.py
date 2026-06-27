"""Pure unit tests for the ActionRequest -> Cedar-request mapping and authoring helpers
(no sidecar spawned)."""

from __future__ import annotations

from antfarm_c11_policy import action_request_to_cedar, entities_for, forbid, permit
from antfarm_core import ActionRequest


def test_mapping_renders_typed_uids():
    req = ActionRequest(
        request_id="m1",
        principal="run-7",
        action="http_get",
        resource="external_api",
        context={"irreversible": True},
    )
    cr = action_request_to_cedar(req)
    assert cr["principal"] == 'Agent::"run-7"'
    assert cr["action"] == 'Action::"http_get"'
    assert cr["resource"] == 'Tool::"external_api"'
    assert cr["context"] == {"irreversible": True}


def test_mapping_quotes_adversarial_ids():
    """An id containing a quote must not break out of the Cedar literal."""
    req = ActionRequest(
        request_id="m2",
        principal='run"7',
        action="a",
        resource="r",
    )
    cr = action_request_to_cedar(req)
    # JSON-quoted -> the embedded quote is escaped, literal stays well-formed.
    assert cr["principal"] == 'Agent::"run\\"7"'


def test_entities_for_synthesises_three():
    req = ActionRequest(request_id="m3", principal="p", action="a", resource="r")
    ents = entities_for(req)
    types = sorted(e["uid"]["type"] for e in ents)
    assert types == ["Action", "Agent", "Tool"]


def test_permit_and_forbid_render_cedar():
    p = permit(principal="run-7", action="http_get", resource="x", policy_id="pid")
    assert p.startswith('@id("pid")')
    assert "permit(" in p and 'Agent::"run-7"' in p and p.rstrip().endswith(";")
    f = forbid(action="http_delete")
    assert f.startswith("forbid(")
    # Unconstrained legs use the bare keyword.
    assert "principal," in f and "resource\n" in f
