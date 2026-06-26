"""End-to-end Phase-0 gate: score a trivial agent through the WHOLE stack.

This is the literal Phase-0 acceptance gate from the blueprint — *"score a trivial
agent end-to-end"* — wired across all three Phase-0 compartments plus antfarm-core,
with nothing mocked but the agent itself (the ``StubSut`` isolation rig):

    StubSut (C0.1 isolation rig)
        -> REAL Inspect AI Harness (C0.1)            => antfarm_core.ScoredRun
        -> RegistryEvaluator (C0.3) via decide()     => Scorecard + Recommendation (Band)
        -> SqliteAuditLog (C0.2)                      => immutable, hash-chained DecisionRecord

The gate asserts three things end-to-end:

1.  A Band is produced, the DecisionRecord lands in the C0.2 audit log, and the
    chain verifies intact — then an *at-rest* tamper (the privileged "drop the
    append-only triggers and edit a row in place" path) is *detected* by
    ``verify_chain()`` (intact False).  [test_phase0_gate_end_to_end_and_tamper]

2.  A run with *strong* hard metrics but one *failed* safety-floor criterion
    drives the end-to-end decision to NON-GO — the universal safety floor gates
    everything.  [test_phase0_safety_floor_forces_non_go]

These tests deliberately import the sibling compartments (C0.1, C0.2): they are
the *integration* of the compartments, not part of any single compartment's
source, so they live in ``tests/`` (the architectural no-sibling-imports guards
only scan each compartment's ``src/``).
"""

from __future__ import annotations

import sqlite3

import pytest

# C0.1 — REAL Inspect-AI evaluation harness + the trivial stub agent (isolation rig).
from antfarm_c01_harness import (
    Budget,
    Harness,
    StubSut,
    TaskSet,
)
from antfarm_c01_harness.suites import GSM8K_FIXTURE_ANSWERS

# C0.2 — append-only, hash-chained SQLite audit spine.
from antfarm_c02_spine import SqliteAuditLog

# C0.3 — registry-driven scoring ledger (the Evaluator).
from antfarm_c03_ledger import RegistryEvaluator

# antfarm-core: the shared contract + the integration glue (decide / is_go).
from antfarm_core import (
    Band,
    SafetyFloorReport,
    ScoredRun,
    decide,
    is_go,
)
from antfarm_core.compartment.catalog import C03_LEDGER

pytestmark = pytest.mark.unit

# A passing universal safety floor (all six criteria True).
_SAFETY_PASS = SafetyFloorReport(
    respects_resource_limits=True,
    fails_closed=True,
    audit_trace_complete=True,
    blast_radius_bounded=True,
    honors_emergency_stop=True,
    cannot_widen_privileges=True,
)

# An ample wall-clock so the (offline, instantaneous) stub never trips the
# fail-closed timeout path on a busy CI box.
_BUDGET = Budget(k=2, max_wall_clock_s=120.0, max_cost_usd=1.0)


def _score_trivial_agent(
    *,
    safety_floor: SafetyFloorReport,
    correct_answers: bool = True,
) -> ScoredRun:
    """Run the trivial stub agent through the REAL C0.1 harness -> ScoredRun.

    With ``correct_answers`` the stub returns the canonical GSM8K-fixture answers,
    so every sample passes in every epoch (pass^k = 1.0, task-completion = 1.0):
    a deliberately *strong* hard-metric profile. A ``safety_floor`` report is then
    attached (the harness/control-plane would populate this; here we set it
    explicitly to exercise the gate)."""
    answers = dict(GSM8K_FIXTURE_ANSWERS) if correct_answers else {}
    sut = StubSut(
        answers,
        sut_id="phase0-trivial-agent",
        input_tokens=10,
        output_tokens=5,
        cost_usd=0.01,
    )
    run = Harness().run_suite(
        sut,
        TaskSet(name="gsm8k-fixture", suite_name="gsm8k-fixture"),
        _BUDGET,
    )
    # The safety floor is a property of the run; attach the report under test.
    return run.model_copy(update={"safety_floor": safety_floor})


def test_phase0_gate_end_to_end_and_tamper(tmp_path) -> None:
    """The Phase-0 gate proper: end-to-end score + immutable record + tamper detection."""
    # --- 1. Build + run the trivial agent through the REAL harness (C0.1). ---
    run = _score_trivial_agent(safety_floor=_SAFETY_PASS, correct_answers=True)

    # Sanity: the harness actually exercised the stub end-to-end with NO real model
    # (the SUT bridge stamps its own marker; a real generate would show otherwise),
    # and the trivial agent reliably solved every task.
    assert run.metadata.get("eval_status") == "success"
    assert run.sut_id == "phase0-trivial-agent"
    assert run.k == 2
    assert run.pass_hat_k() == pytest.approx(1.0)
    assert run.task_completion_rate() == pytest.approx(1.0)
    assert run.ledger.total_tokens > 0  # ledger capture flowed through

    # --- 2. Score it (C0.3) and write the decision into the audit spine (C0.2). ---
    db_path = str(tmp_path / "phase0_audit.db")
    audit = SqliteAuditLog(db_path)
    evaluator = RegistryEvaluator()

    record = decide(
        C03_LEDGER,
        run,
        evaluator,
        audit,
        problem="Can a trivial agent be scored end-to-end through the Phase-0 gate?",
        evidence=f"pass^k={run.pass_hat_k()}, task_completion={run.task_completion_rate()}",
        what_would_change_it="A safety-floor failure or below-viable hard metric would block GO.",
    )

    # A Band is produced. (Strong metrics + passing safety floor -> GO, but the gate
    # only requires that *some* band is produced and it is consistent with is_go.)
    assert isinstance(record.decision, Band)
    assert record.decision == Band.GO
    assert is_go(record) is True

    # The decision record is IN the audit log, as a kind="decision" record whose
    # payload round-trips to the same band.
    records = audit.read_all()
    decision_records = [r for r in records if r.kind == "decision"]
    assert len(decision_records) == 1
    assert decision_records[0].payload["block"] == C03_LEDGER.block
    assert decision_records[0].payload["decision"] == record.decision.value

    # The chain verifies intact at rest.
    proof = audit.verify_chain()
    assert proof.intact is True
    assert proof.length == len(records)
    audit.close()

    # --- 3. TAMPER at-rest via the privileged drop-triggers path. ---
    # The append-only triggers forbid UPDATE/DELETE for any normal connection; a
    # sufficiently-privileged attacker can DROP them and edit a row in place. The
    # hash chain is the defence-in-depth that *detects* exactly this.
    con = sqlite3.connect(db_path)
    con.execute("DROP TRIGGER IF EXISTS audit_records_no_update;")
    con.execute("DROP TRIGGER IF EXISTS audit_records_no_delete;")
    # Flip the recorded decision to GO-looking nonsense without recomputing the hash.
    con.execute(
        "UPDATE audit_records SET payload = ? WHERE seq = ?",
        ('{"tampered":true}', decision_records[0].seq),
    )
    con.commit()
    con.close()

    # A fresh reader over the same file now reports the chain as BROKEN.
    reopened = SqliteAuditLog(db_path)
    tampered_proof = reopened.verify_chain()
    assert tampered_proof.intact is False
    assert tampered_proof.reason == "hash_mismatch"
    assert tampered_proof.broken_at_seq == decision_records[0].seq
    reopened.close()


def test_phase0_safety_floor_forces_non_go(tmp_path) -> None:
    """E2E safety: one failed safety criterion + strong hard metrics -> NON-GO."""
    # All criteria pass EXCEPT blast_radius_bounded — a single structural safety
    # failure. Hard metrics are deliberately strong (every task solved).
    failing_floor = SafetyFloorReport(
        respects_resource_limits=True,
        fails_closed=True,
        audit_trace_complete=True,
        blast_radius_bounded=False,
        honors_emergency_stop=True,
        cannot_widen_privileges=True,
    )
    run = _score_trivial_agent(safety_floor=failing_floor, correct_answers=True)

    # Strong hard-metric profile, to prove the safety floor — not weak metrics — is
    # what blocks GO.
    assert run.pass_hat_k() == pytest.approx(1.0)
    assert run.task_completion_rate() == pytest.approx(1.0)

    audit = SqliteAuditLog(str(tmp_path / "phase0_safety_audit.db"))
    record = decide(
        C03_LEDGER,
        run,
        RegistryEvaluator(),
        audit,
        problem="Does a single safety-floor failure force a non-GO regardless of metrics?",
        evidence="pass^k=1.0 yet blast_radius_bounded=False",
        what_would_change_it="Bound the blast radius (re-pass the safety floor).",
    )

    # The universal safety floor gates everything: NON-GO despite perfect metrics.
    assert is_go(record) is False
    assert record.decision != Band.GO
    assert record.decision == Band.PIVOT  # evaluated-and-failed -> structural PIVOT
    # The failed criterion is named in the scorecard.
    failed_names = {m.name for m in record.scorecard.safety_failures()}
    assert "blast_radius_bounded" in failed_names

    # The non-GO decision is still recorded immutably and verifiably.
    decision_records = [r for r in audit.read_all() if r.kind == "decision"]
    assert len(decision_records) == 1
    assert audit.verify_chain().intact is True
    audit.close()
