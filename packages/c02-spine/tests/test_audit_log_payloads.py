"""Regression: append() must canonicalize payloads via antfarm_core.canonical_json.

The hand-rolled json.dumps it used to call omitted default=str (so a datetime/Decimal
payload crashed append() even though the hashing path tolerated it) and ensure_ascii=False
(so the stored TEXT diverged from the canonical bytes the hash is taken over). Both are
fixed by delegating to the single canonical_json helper.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from antfarm_c02_spine import SqliteAuditLog

pytestmark = pytest.mark.unit


def test_non_json_native_payload_does_not_crash_and_chain_intact():
    log = SqliteAuditLog()
    ts = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    log.append(kind="event", actor="a", payload={"when": ts, "n": 1})
    proof = log.verify_chain()
    assert proof.intact is True
    # default=str coerces the datetime; it round-trips as a string.
    stored = log.read_all()[0].payload["when"]
    assert isinstance(stored, str)


def test_non_ascii_payload_round_trips_and_chain_intact():
    log = SqliteAuditLog()
    name = "café—ünïcödé—汉字"
    log.append(kind="event", actor="a", payload={"name": name})
    assert log.verify_chain().intact is True
    assert log.read_all()[0].payload["name"] == name
