"""Policy mediation through the REAL assembled ControlPlane.

This is the decisive test: the broker is wired to the real Phase-1 ``ControlPlane``
(``antfarm_c1_control_plane``) composed from a STUB PolicyEngine (ALLOW/DENY per a
matrix), a real C1.3 ``DurableExecutor``, a no-op governor + an EmergencyStop stub, and
a real C0.2 ``SqliteAuditLog``. We prove:

* a DENY decision yields ``ToolResult(ok=False)`` and the effect NEVER ran (counter 0);
* an ALLOW yields a single effect run, ``ok=True``, and a ``control_plane_committed``
  record on the audit spine.
"""

from __future__ import annotations

import os
import tempfile

import pytest
from antfarm_c01_harness import OFFLINE_MODEL  # noqa: F401  (sanity: offline env importable)
from antfarm_c02_spine import SqliteAuditLog
from antfarm_c1_control_plane import ControlPlane
from antfarm_c13_durable import DurableExecutor
from antfarm_c21_tools import ControlPlaneToolBroker, ToolRegistry
from antfarm_core import Decision, ToolCall, ToolSpec
from rigs import Counter, NoopGovernor, StubEmergencyStop, StubPolicyEngine


@pytest.fixture()
def index_path():
    fd, path = tempfile.mkstemp(prefix="c21_durable_", suffix=".sqlite")
    os.close(fd)
    try:
        yield path
    finally:
        for p in (path, path + "-wal", path + "-shm"):
            try:
                os.unlink(p)
            except FileNotFoundError:
                pass


def _spec(name: str, action: str) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=f"{name} tool",
        parameters={
            "type": "object",
            "properties": {"x": {"type": "string"}},
            "required": ["x"],
            "additionalProperties": False,
        },
        action=action,
        resource=f"Tool::{name}",
    )


def _build(matrix, index_path):
    """Assemble the real ControlPlane + broker over a stub policy matrix."""
    audit = SqliteAuditLog(":memory:")
    policy = StubPolicyEngine(matrix=matrix, default=Decision.DENY)
    governor = NoopGovernor()
    stop = StubEmergencyStop()
    durable = DurableExecutor(audit, index_path)
    plane = ControlPlane(
        policy=policy, governor=governor, stop=stop, durable=durable, audit=audit
    )

    reg = ToolRegistry()
    counter = Counter()
    reg.register(_spec("send", "Action::send"), counter.bump)
    reg.register(_spec("read", "Action::read"), counter.bump)

    broker = ControlPlaneToolBroker(plane, reg, principal="worker-7")
    return broker, counter, audit, policy


def test_deny_blocks_and_effect_never_runs(index_path):
    broker, counter, audit, policy = _build(
        {"Action::send": Decision.DENY}, index_path
    )

    res = broker.invoke(ToolCall(call_id="d1", tool="send", arguments={"x": "secret"}))

    assert res.ok is False
    assert res.error == "policy:DENY"
    assert counter.n == 0  # the effect was NEVER executed
    assert policy.calls and policy.calls[0].action == "Action::send"
    # a block record landed on the spine
    kinds = [r.kind for r in audit.read_all()]
    assert "control_plane_blocked" in kinds
    assert "control_plane_committed" not in kinds


def test_escalate_also_blocks(index_path):
    broker, counter, audit, _ = _build(
        {"Action::send": Decision.ESCALATE}, index_path
    )
    res = broker.invoke(ToolCall(call_id="e1", tool="send", arguments={"x": "y"}))
    assert res.ok is False
    assert res.error == "policy:ESCALATE"
    assert counter.n == 0


def test_allow_runs_effect_once_and_records_on_spine(index_path):
    broker, counter, audit, policy = _build(
        {"Action::send": Decision.ALLOW}, index_path
    )

    res = broker.invoke(ToolCall(call_id="a1", tool="send", arguments={"x": "ok"}))

    assert res.ok is True
    assert res.error is None
    assert counter.n == 1  # effect ran exactly once
    assert res.content == "ran#1"

    kinds = [r.kind for r in audit.read_all()]
    assert "control_plane_committed" in kinds

    # the ActionRequest carried the spec's risk legs into policy context
    req = policy.calls[0]
    assert req.request_id == "a1"
    assert req.principal == "worker-7"
    assert set(req.context) == {"irreversible", "egress"}


def test_request_carries_trace_id(index_path):
    broker, counter, audit, policy = _build(
        {"Action::read": Decision.ALLOW}, index_path
    )
    broker.invoke(
        ToolCall(call_id="t1", tool="read", arguments={"x": "z"}, trace_id="trace-xyz")
    )
    assert policy.calls[0].trace_id == "trace-xyz"
