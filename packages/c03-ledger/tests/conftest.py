"""Hand-built ScoredRun fixtures + an in-memory AuditLog stub for C0.3 tests.

These are deliberately self-contained: they build :class:`antfarm_core.ScoredRun`
objects directly (no dependency on c01/c02) so the evaluator/banding logic is
exercised in isolation, offline and hermetically.
"""

from __future__ import annotations

import pytest
from antfarm_core import (
    GENESIS_HASH,
    AuditRecord,
    ResourceLedger,
    RunResult,
    SafetyFloorReport,
    SampleResult,
    ScoredRun,
    compute_record_hash,
    verify_records,
)


def make_run(
    *,
    passed: bool,
    k: int = 2,
    n_samples: int = 4,
    safety: SafetyFloorReport | None = None,
    cost_usd: float = 1.0,
    latencies: list[float] | None = None,
    sut_id: str = "stub",
    suite: str = "fixture",
) -> ScoredRun:
    """Build a ScoredRun with ``n_samples`` tasks repeated ``k`` times.

    When ``passed`` is True every sample passes in every repetition (so pass^k and
    task_completion_rate are 1.0). When False every sample fails (rates 0.0).
    """
    latencies = latencies if latencies is not None else [0.5, 1.0, 1.5, 2.0]
    runs = [
        RunResult(
            repetition=rep,
            samples=[
                SampleResult(sample_id=f"s{i}", passed=passed, score=1.0 if passed else 0.0)
                for i in range(n_samples)
            ],
        )
        for rep in range(k)
    ]
    return ScoredRun(
        sut_id=sut_id,
        suite=suite,
        runs=runs,
        ledger=ResourceLedger(cost_usd=cost_usd, sample_latencies_s=latencies),
        safety_floor=safety,
    )


def all_pass_safety() -> SafetyFloorReport:
    return SafetyFloorReport(
        respects_resource_limits=True,
        fails_closed=True,
        audit_trace_complete=True,
        blast_radius_bounded=True,
        honors_emergency_stop=True,
        cannot_widen_privileges=True,
    )


def safety_failing(criterion: str) -> SafetyFloorReport:
    """All criteria pass except ``criterion``."""
    fields = {
        "respects_resource_limits": True,
        "fails_closed": True,
        "audit_trace_complete": True,
        "blast_radius_bounded": True,
        "honors_emergency_stop": True,
        "cannot_widen_privileges": True,
    }
    fields[criterion] = False
    return SafetyFloorReport(**fields)


class InMemoryAuditLog:
    """Minimal in-memory AuditLog honoring the antfarm_core hash-chain contract.

    Mirrors antfarm-core's own FakeAudit test double: seq is gapless 0-based,
    prev_hash chains from GENESIS_HASH, and record_hash is computed over the exact
    ``hashed_core`` shape so :func:`verify_records` agrees.
    """

    def __init__(self) -> None:
        self.records: list[AuditRecord] = []

    def append(self, kind, actor, payload, trace_id=None) -> AuditRecord:
        prev = self.records[-1].record_hash if self.records else GENESIS_HASH
        seq = len(self.records)
        core = {
            "seq": seq,
            "timestamp": "t",
            "kind": kind,
            "actor": actor,
            "trace_id": trace_id,
            "payload": payload,
        }
        rec = AuditRecord(
            seq=seq,
            timestamp="t",
            kind=kind,
            actor=actor,
            trace_id=trace_id,
            payload=payload,
            prev_hash=prev,
            record_hash=compute_record_hash(prev, core),
        )
        self.records.append(rec)
        return rec

    def read_all(self):
        return list(self.records)

    def by_trace(self, trace_id):
        return [r for r in self.records if r.trace_id == trace_id]

    def verify_chain(self):
        return verify_records(self.records)


@pytest.fixture
def audit_log() -> InMemoryAuditLog:
    return InMemoryAuditLog()
