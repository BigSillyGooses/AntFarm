"""The audit-spine contract: append-only, hash-chained, tamper-evident.

C0.2 implements `AuditLog`; this module owns the *record schema* and the
*hash-chaining scheme* so the producer (C0.2) and any independent verifier compute
identical hashes. Every later phase's safety floor requires "a complete,
append-only, hash-verifiable audit trace" — this is its load-bearing contract.

Chaining:  record_hash = sha256( prev_hash_hex || canonical_json(hashed_core) )
where `hashed_core` is exactly {seq, timestamp, kind, actor, trace_id, payload}
and the genesis record uses prev_hash = GENESIS_HASH.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

GENESIS_HASH = "0" * 64


def canonical_json(payload: Any) -> bytes:
    """Deterministic JSON encoding used for hashing (sorted keys, no whitespace)."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    ).encode("utf-8")


def compute_record_hash(prev_hash: str, hashed_core: dict[str, Any]) -> str:
    """The single source of truth for a record's hash. Used by C0.2 and verifiers."""
    h = hashlib.sha256()
    h.update(prev_hash.encode("utf-8"))
    h.update(canonical_json(hashed_core))
    return h.hexdigest()


class AuditRecord(BaseModel):
    """One immutable entry in the chain."""

    model_config = ConfigDict(extra="forbid")

    seq: int
    timestamp: str
    kind: str  # e.g. "span" | "decision" | "event"
    actor: str
    trace_id: str | None = None
    payload: dict = Field(default_factory=dict)
    prev_hash: str
    record_hash: str

    def hashed_core(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "timestamp": self.timestamp,
            "kind": self.kind,
            "actor": self.actor,
            "trace_id": self.trace_id,
            "payload": self.payload,
        }

    def recompute_hash(self) -> str:
        return compute_record_hash(self.prev_hash, self.hashed_core())


class IntegrityProof(BaseModel):
    """Result of verifying the whole chain."""

    model_config = ConfigDict(extra="forbid")

    intact: bool
    length: int
    head_hash: str | None = None
    broken_at_seq: int | None = None
    reason: str | None = None  # "hash_mismatch" | "seq_gap" | "prev_hash_mismatch" | None


def verify_records(records: list[AuditRecord]) -> IntegrityProof:
    """Pure verifier over an ordered record list.

    Catches byte-flips (hash mismatch), deletions (seq gap), and reorders /
    splices (prev_hash mismatch). Shared by C0.2 and any external auditor so the
    integrity check does not depend on trusting the store.
    """
    prev_hash = GENESIS_HASH
    expected_seq = 0
    for rec in records:
        if rec.seq != expected_seq:
            return IntegrityProof(
                intact=False, length=len(records), broken_at_seq=rec.seq, reason="seq_gap"
            )
        if rec.prev_hash != prev_hash:
            return IntegrityProof(
                intact=False,
                length=len(records),
                broken_at_seq=rec.seq,
                reason="prev_hash_mismatch",
            )
        if rec.recompute_hash() != rec.record_hash:
            return IntegrityProof(
                intact=False,
                length=len(records),
                broken_at_seq=rec.seq,
                reason="hash_mismatch",
            )
        prev_hash = rec.record_hash
        expected_seq += 1
    return IntegrityProof(
        intact=True,
        length=len(records),
        head_hash=records[-1].record_hash if records else GENESIS_HASH,
    )


@runtime_checkable
class AuditLog(Protocol):
    """Append-only, hash-chained, tamper-evident log. Implemented by C0.2."""

    def append(
        self, kind: str, actor: str, payload: dict, trace_id: str | None = None
    ) -> AuditRecord: ...

    def read_all(self) -> list[AuditRecord]: ...

    def by_trace(self, trace_id: str) -> list[AuditRecord]: ...

    def verify_chain(self) -> IntegrityProof: ...


@runtime_checkable
class SpanIngest(Protocol):
    """Ingests standardized telemetry spans into the audit spine. Implemented by C0.2."""

    def ingest_span(self, span: dict, trace_id: str | None = None) -> AuditRecord: ...
