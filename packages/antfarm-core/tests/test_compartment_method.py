"""C0-core: the Compartment Method engine — decide() scores and writes an
immutable decision record into the audit spine."""

from antfarm_core import (
    GENESIS_HASH,
    AuditRecord,
    Band,
    Recommendation,
    Scorecard,
    ScoredRun,
    compute_record_hash,
    decide,
    is_go,
    verify_records,
)
from antfarm_core.compartment.catalog import C01_HARNESS


class FakeAudit:
    """In-memory AuditLog stand-in honoring the hash-chaining contract."""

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


class FakeEvaluator:
    def __init__(self, band: Band) -> None:
        self.band = band

    def score_run(self, run, block, relevant_metrics=None):
        sc = Scorecard(
            block=block,
            safety_floor_evaluated=True,
            safety_floor_pass=(self.band == Band.GO),
        )
        return sc, Recommendation(band=self.band, rationale="fake")


def test_decide_writes_immutable_decision_record():
    spec = C01_HARNESS.model_copy(deep=True)
    audit = FakeAudit()
    record = decide(
        spec,
        ScoredRun(sut_id="stub", suite="t"),
        FakeEvaluator(Band.GO),
        audit,
        problem="Is Inspect AI a viable harness backend?",
        evidence="offline fixture scored exactly",
        what_would_change_it="a cheaper harness with equal capture",
    )
    assert record.decision == Band.GO
    assert is_go(record)
    assert spec.decision_record is record
    assert len(audit.records) == 1
    assert audit.records[0].kind == "decision"
    assert audit.verify_chain().intact is True
    # options default to the spec's pivot candidates
    assert record.options == spec.pivot_candidates


def test_decide_non_go_band_is_recorded():
    spec = C01_HARNESS.model_copy(deep=True)
    audit = FakeAudit()
    record = decide(
        spec,
        ScoredRun(sut_id="stub", suite="t"),
        FakeEvaluator(Band.PIVOT),
        audit,
        problem="p",
        evidence="e",
        what_would_change_it="w",
    )
    assert record.decision == Band.PIVOT
    assert not is_go(record)
    assert audit.verify_chain().intact is True
