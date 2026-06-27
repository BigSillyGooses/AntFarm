"""Idempotency: same call_id twice -> effect runs once, second result is a replay.

Routed through the REAL ControlPlane + real C1.3 DurableExecutor, so this exercises the
genuine commit-once journal (not a stub), proving no duplicate side-effect on retry.
"""

from __future__ import annotations

import os
import tempfile

import pytest
from antfarm_c02_spine import SqliteAuditLog
from antfarm_c1_control_plane import ControlPlane
from antfarm_c13_durable import DurableExecutor
from antfarm_c21_tools import ControlPlaneToolBroker, ToolRegistry
from antfarm_core import Decision, ToolCall, ToolSpec
from rigs import Counter, NoopGovernor, StubEmergencyStop, StubPolicyEngine


@pytest.fixture()
def index_path():
    fd, path = tempfile.mkstemp(prefix="c21_idem_", suffix=".sqlite")
    os.close(fd)
    try:
        yield path
    finally:
        for p in (path, path + "-wal", path + "-shm"):
            try:
                os.unlink(p)
            except FileNotFoundError:
                pass


def _broker(index_path):
    audit = SqliteAuditLog(":memory:")
    policy = StubPolicyEngine(default=Decision.ALLOW)
    durable = DurableExecutor(audit, index_path)
    plane = ControlPlane(
        policy=policy,
        governor=NoopGovernor(),
        stop=StubEmergencyStop(),
        durable=durable,
        audit=audit,
    )
    reg = ToolRegistry()
    counter = Counter()
    reg.register(
        ToolSpec(
            name="commit",
            description="commit tool",
            parameters={
                "type": "object",
                "properties": {"x": {"type": "string"}},
                "required": ["x"],
                "additionalProperties": False,
            },
            action="Action::commit",
            resource="Tool::commit",
        ),
        counter.bump,
    )
    return ControlPlaneToolBroker(plane, reg, principal="worker-9"), counter


def test_same_call_id_runs_effect_once_second_is_replay(index_path):
    broker, counter = _broker(index_path)
    call = ToolCall(call_id="same-key", tool="commit", arguments={"x": "v"})

    first = broker.invoke(call)
    second = broker.invoke(call)

    assert first.ok is True
    assert first.replayed is False
    assert second.ok is True
    assert second.replayed is True  # served from the durable journal
    assert counter.n == 1  # effect ran ONCE across both invocations
    # identical content surfaced on the replay
    assert first.content == second.content == "ran#1"


def test_distinct_call_ids_run_effect_each(index_path):
    broker, counter = _broker(index_path)
    broker.invoke(ToolCall(call_id="k1", tool="commit", arguments={"x": "a"}))
    broker.invoke(ToolCall(call_id="k2", tool="commit", arguments={"x": "b"}))
    assert counter.n == 2
