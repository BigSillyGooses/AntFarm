"""Audit-spine emission: each authorize() writes exactly one hash-chained
``policy_decision`` record into a REAL SqliteAuditLog, and the chain verifies.
"""

from __future__ import annotations

from antfarm_core import ActionRequest, Decision


def _req(rid, action, ctx=None):
    return ActionRequest(
        request_id=rid,
        principal="run-7",
        action=action,
        resource="external_api",
        context=ctx or {},
        trace_id=f"trace-{rid}",
    )


def test_one_record_per_authorize(client, audit):
    client.authorize(_req("a1", "http_get"))
    client.authorize(_req("a2", "http_delete"))
    client.authorize(_req("a3", "http_post", {"irreversible": True}))
    records = [r for r in audit.read_all() if r.kind == "policy_decision"]
    assert len(records) == 3
    decisions = [r.payload["decision"] for r in records]
    assert decisions == [
        Decision.ALLOW.value,
        Decision.DENY.value,
        Decision.ESCALATE.value,
    ]


def test_record_carries_disposition_and_matched_policies(client, audit):
    client.authorize(_req("b1", "http_get"))
    rec = [r for r in audit.read_all() if r.kind == "policy_decision"][-1]
    assert rec.payload["decision"] == Decision.ALLOW.value
    assert rec.payload["request_id"] == "b1"
    assert "allow_get" in rec.payload["matched_policies"]
    assert rec.payload["fail_closed"] is False
    assert rec.trace_id == "trace-b1"


def test_chain_verifies_after_emissions(client, audit):
    for i in range(5):
        client.authorize(_req(f"c{i}", "http_get"))
    proof = audit.verify_chain()
    assert proof.intact is True
    assert proof.length >= 5


def test_records_addressable_by_trace(client, audit):
    client.authorize(_req("t1", "http_get"))
    by = audit.by_trace("trace-t1")
    kinds = [r.kind for r in by]
    assert "policy_decision" in kinds
