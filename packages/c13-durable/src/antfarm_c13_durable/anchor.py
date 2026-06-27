"""The EXTERNAL anchor — an append-only file OUTSIDE the audit DB.

This is what actually closes the C0.2 tail-truncation gap documented in the spine:
the hash chain links each record only to its predecessor, so an attacker who drops
the spine's append-only triggers, DELETEs a contiguous run of the *newest* records,
and resumes appending produces a chain that re-verifies cleanly from genesis. The
spine alone cannot tell that a tail was lopped off.

The anchor breaks that symmetry by recording, in a store the attacker would have to
ALSO compromise, the chain's ``(length, head_hash)`` at points in time. On
verification we compare the live chain against the *latest* anchor:

  - live length < anchored length          -> tail was truncated  (intact=False)
  - live length == anchored, head differs   -> head was rewritten   (intact=False)
  - live length >= anchored, anchored head
    still present at its seq                 -> intact (chain only grew)

Crucially the anchor must live OUTSIDE the audit sqlite db — a same-db anchor table
would be truncated/dropped in the very same privileged transaction that lops the
tail, so it could not witness the loss. Hence: a plain append-only text file.
"""

from __future__ import annotations

import json
import os
import threading
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from antfarm_core.audit import AuditLog


class AnchorVerdict(BaseModel):
    """Result of comparing the live chain against the external anchor."""

    model_config = ConfigDict(extra="forbid")

    intact: bool
    reason: str | None = None
    anchored_length: int | None = None
    live_length: int | None = None
    anchored_head: str | None = None
    live_head: str | None = None


class AnchorStore:
    """An append-only file of ``(length, head_hash)`` anchor lines, one JSON per line.

    Append-only by discipline: we only ever ``open(..., "a")`` and fsync. Truncating
    or rewriting this file is itself a detectable tamper (line count can only grow),
    but its load-bearing job is simply to *exist outside* the audit db so it survives
    a privileged truncation of the spine.
    """

    def __init__(self, anchor_path: str) -> None:
        self.anchor_path = anchor_path
        self._lock = threading.RLock()
        # Touch the file so an empty anchor store is a real, openable path.
        if not os.path.exists(anchor_path):
            parent = os.path.dirname(anchor_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(anchor_path, "a", encoding="utf-8"):
                pass

    def write(self, length: int, head_hash: str) -> None:
        """Append one anchor line recording the chain's current (length, head_hash)."""
        line = json.dumps(
            {"length": int(length), "head_hash": head_hash},
            sort_keys=True,
            separators=(",", ":"),
        )
        with self._lock:
            with open(self.anchor_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
                fh.flush()
                os.fsync(fh.fileno())

    def anchor_chain(self, audit_log: AuditLog) -> AnchorVerdict:
        """Convenience: snapshot the live chain's (length, head) into the anchor."""
        proof = audit_log.verify_chain()
        head = proof.head_hash or ""
        self.write(proof.length, head)
        return AnchorVerdict(
            intact=True,
            anchored_length=proof.length,
            anchored_head=head,
            live_length=proof.length,
            live_head=head,
        )

    def latest(self) -> tuple[int, str] | None:
        """The most recent anchor (length, head_hash), or None if never anchored."""
        with self._lock:
            try:
                with open(self.anchor_path, encoding="utf-8") as fh:
                    lines = [ln for ln in fh.read().splitlines() if ln.strip()]
            except FileNotFoundError:
                return None
        if not lines:
            return None
        rec = json.loads(lines[-1])
        return int(rec["length"]), rec["head_hash"]


def verify_against_anchor(audit_log: AuditLog, anchor: AnchorStore) -> AnchorVerdict:
    """Compare the live audit chain to the latest external anchor.

    Detects at-rest tail truncation that the spine's own ``verify_chain`` cannot:
    the live chain may re-verify cleanly from genesis yet be shorter than, or have a
    different head than, what was anchored.
    """
    latest = anchor.latest()
    records = audit_log.read_all()
    live_length = len(records)
    live_head = records[-1].record_hash if records else None

    if latest is None:
        # Nothing anchored yet — anchor makes no claim, so it cannot witness loss.
        return AnchorVerdict(
            intact=True,
            reason="no_anchor",
            live_length=live_length,
            live_head=live_head,
        )

    anchored_length, anchored_head = latest

    if live_length < anchored_length:
        return AnchorVerdict(
            intact=False,
            reason="tail_truncated",
            anchored_length=anchored_length,
            live_length=live_length,
            anchored_head=anchored_head,
            live_head=live_head,
        )

    # Length is >= anchored. The record that was the anchored head must still be
    # present, unchanged, at seq == anchored_length - 1. If it isn't, the tail was
    # rewritten (deleted-then-reappended different records, or head edited).
    if anchored_length == 0:
        # Anchored an empty chain; any current state with length>=0 is consistent.
        return AnchorVerdict(
            intact=True,
            anchored_length=anchored_length,
            live_length=live_length,
            anchored_head=anchored_head,
            live_head=live_head,
        )

    anchored_head_seq = anchored_length - 1
    record_at_anchor = (
        records[anchored_head_seq] if anchored_head_seq < live_length else None
    )
    if record_at_anchor is None or record_at_anchor.record_hash != anchored_head:
        return AnchorVerdict(
            intact=False,
            reason="head_mismatch",
            anchored_length=anchored_length,
            live_length=live_length,
            anchored_head=anchored_head,
            live_head=live_head,
        )

    return AnchorVerdict(
        intact=True,
        anchored_length=anchored_length,
        live_length=live_length,
        anchored_head=anchored_head,
        live_head=live_head,
    )
