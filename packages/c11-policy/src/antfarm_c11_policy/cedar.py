"""Cedar policy-authoring helpers + the ActionRequest -> Cedar-request mapping.

This module is the *only* place that knows the Cedar entity-type names and how an
``antfarm_core.ActionRequest`` is shaped into the dict ``cedarpy.is_authorized``
expects. It is pure (no sockets, no cedarpy evaluation) so both the agent-side client
and the sidecar can share the mapping, and so it can be unit-tested without spawning a
process.

Entity model (deliberately tiny — simplicity-first):
    principal -> Agent::"<principal-id>"
    action    -> Action::"<action-id>"
    resource  -> Tool::"<resource-id>"
    context   -> passed through verbatim as the Cedar request ``context`` record.

Cedar requires every uid referenced by the request to exist in the ``entities`` list,
so :func:`entities_for` synthesises the three principal/action/resource entities for a
request when the caller has not supplied a richer entity store.
"""

from __future__ import annotations

from typing import Any

from antfarm_core import ActionRequest

PRINCIPAL_TYPE = "Agent"
ACTION_TYPE = "Action"
RESOURCE_TYPE = "Tool"


def _euid(entity_type: str, entity_id: str) -> str:
    """Render a Cedar entity-uid literal, e.g. ``Agent::"run-7"``.

    The id is JSON-quoted so embedded quotes/backslashes cannot break out of the
    literal (defends the request mapping against adversarial principal/resource ids).
    """
    import json

    return f"{entity_type}::{json.dumps(entity_id)}"


def action_request_to_cedar(request: ActionRequest) -> dict[str, Any]:
    """Map an ActionRequest to the dict shape ``cedarpy.is_authorized`` expects.

    ``context`` is copied verbatim; risk attributes (irreversibility, egress,
    Rule-of-Two legs, ...) ride along as Cedar ``context`` and are matched by
    ``when {...}`` clauses in the policy text.
    """
    return {
        "principal": _euid(PRINCIPAL_TYPE, request.principal),
        "action": _euid(ACTION_TYPE, request.action),
        "resource": _euid(RESOURCE_TYPE, request.resource),
        "context": dict(request.context),
    }


def entities_for(request: ActionRequest) -> list[dict[str, Any]]:
    """Synthesise the minimal entity set a bare request references.

    Returns the three principal/action/resource entities with empty attrs/parents.
    A deployment with hierarchy/attributes supplies its own entity list instead; this
    is the deny-by-default fallback so an unknown uid still evaluates (to DENY).
    """
    return [
        {"uid": {"type": PRINCIPAL_TYPE, "id": request.principal}, "attrs": {}, "parents": []},
        {"uid": {"type": ACTION_TYPE, "id": request.action}, "attrs": {}, "parents": []},
        {"uid": {"type": RESOURCE_TYPE, "id": request.resource}, "attrs": {}, "parents": []},
    ]


def permit(
    *,
    principal: str | None = None,
    action: str | None = None,
    resource: str | None = None,
    when: str | None = None,
    policy_id: str | None = None,
) -> str:
    """Author a Cedar ``permit`` policy. ``None`` legs become the unconstrained scope
    (``principal`` / ``action`` / ``resource``). ``when`` is a raw Cedar bool expr.
    """
    return _rule("permit", principal, action, resource, when, policy_id)


def forbid(
    *,
    principal: str | None = None,
    action: str | None = None,
    resource: str | None = None,
    when: str | None = None,
    policy_id: str | None = None,
) -> str:
    """Author a Cedar ``forbid`` policy (overrides any permit — defence in depth)."""
    return _rule("forbid", principal, action, resource, when, policy_id)


def _scope_leg(keyword: str, entity_type: str, entity_id: str | None) -> str:
    if entity_id is None:
        return keyword
    return f"{keyword} == {_euid(entity_type, entity_id)}"


def _rule(
    effect: str,
    principal: str | None,
    action: str | None,
    resource: str | None,
    when: str | None,
    policy_id: str | None,
) -> str:
    head = f'@id("{policy_id}")\n' if policy_id else ""
    legs = ", ".join(
        [
            _scope_leg("principal", PRINCIPAL_TYPE, principal),
            _scope_leg("action", ACTION_TYPE, action),
            _scope_leg("resource", RESOURCE_TYPE, resource),
        ]
    )
    cond = f"\nwhen {{ {when} }}" if when else ""
    return f"{head}{effect}(\n  {legs}\n){cond};"
