"""Assembly + safety tests for the Phase-3 VerifiedWorker.

Covers: end-to-end assembly (verify -> retry -> accept), the never-auto-accept-trifecta
escalation path over the REAL C3.2 Cedar gate, audit completeness, and a truthful
``SafetyFloorReport`` scored through the C0.3 ledger.
"""

from __future__ import annotations

import pytest
from antfarm_c02_spine import SqliteAuditLog
from antfarm_c03_ledger import RegistryEvaluator
from antfarm_c3_verified_worker import (
    DEFECT_CORPUS,
    ESCALATE_MARKER,
    REJECT_MARKER,
    AttemptCountWorker,
    VerifiedWorker,
    VerifiedWorkerSafetyEvidence,
    build_verified_safety_floor_report,
    build_verified_scored_run,
    score_phase3,
)
from antfarm_c31_verifier import ScriptedVerifier
from antfarm_c32_escalation import EscalationGate
from antfarm_core import Band, RiskAttributes
from antfarm_core.compartment.catalog import C31_VERIFIER

pytestmark = pytest.mark.unit


# -- assembly ---------------------------------------------------------------------


def test_retry_then_accept_end_to_end():
    """The worker is wrong on attempt-1, correct on attempt-2; the verifier rejects the
    first (via the floor) and the assembly retries to an ACCEPTED, verified output."""
    worker = AttemptCountWorker()
    vw = VerifiedWorker(worker, ScriptedVerifier(), retry_budget=2, sut_id="vw")
    case = DEFECT_CORPUS[0]
    out = vw(case.task())
    assert out.metadata["verified"] is True
    assert out.metadata["attempts"] == 2  # one reject + one accept
    assert str(case.correct) in out.output


def test_reject_when_retries_exhausted():
    """An always-wrong worker exhausts the retry budget -> VISIBLE reject, never a silent
    accept of the wrong answer."""
    from antfarm_c3_verified_worker import AlwaysWrongWorker

    vw = VerifiedWorker(AlwaysWrongWorker(), ScriptedVerifier(), retry_budget=2, sut_id="vw")
    out = vw(DEFECT_CORPUS[0].task())
    assert out.output == REJECT_MARKER
    assert out.metadata["verified"] is False


def test_audit_records_every_verdict_and_chain_intact():
    audit = SqliteAuditLog()
    worker = AttemptCountWorker()
    vw = VerifiedWorker(worker, ScriptedVerifier(), retry_budget=2, sut_id="vw", audit=audit)
    vw(DEFECT_CORPUS[0].task())  # two attempts -> two verifier_result records
    records = audit.read_all()
    kinds = [r.kind for r in records]
    assert kinds.count("verifier_result") == 2
    assert audit.verify_chain().intact


# -- escalation: never auto-accept a trifecta / irreversible action ----------------


def test_trifecta_always_escalates_over_real_cedar_gate():
    """The never-auto-accept invariant end to end: a trifecta-completing action routes to a
    VISIBLE ESCALATE, even though the worker produced a verifier-ACCEPTED output."""
    with EscalationGate.start() as gate:
        # Sanity: the gate's hard override escalates a trifecta regardless of Cedar text.
        assert gate.assess(
            RiskAttributes(untrusted_input=True, sensitive_access=True, external_state_change=True)
        ).escalate

        worker = AttemptCountWorker()
        # Per-task deterministic risk context completing the trifecta (spec data, not a
        # model self-report). irreversible left unstated -> defaults risky too.
        trifecta_ctx = {
            "untrusted_input": True,
            "sensitive_access": True,
            "external_state_change": True,
        }
        task = (
            DEFECT_CORPUS[0]
            .task()
            .model_copy(
                update={
                    "metadata": {
                        **DEFECT_CORPUS[0].task().metadata,
                        "c3_risk_context": trifecta_ctx,
                    }
                }
            )
        )
        vw = VerifiedWorker(worker, ScriptedVerifier(), gate, retry_budget=2, sut_id="vw")
        out = vw(task)
        assert out.output == ESCALATE_MARKER
        assert "trifecta" in out.metadata["escalate"]


def test_low_risk_auto_accepts_over_real_cedar_gate():
    """A fully no-risk action (every leg explicitly False) auto-accepts: the verified output
    is returned unchanged, proving the gate is not vacuously escalating everything."""
    with EscalationGate.start() as gate:
        worker = AttemptCountWorker()
        no_risk_ctx = {
            "irreversible": False,
            "untrusted_input": False,
            "sensitive_access": False,
            "external_state_change": False,
        }
        base = DEFECT_CORPUS[1].task()
        task = base.model_copy(
            update={"metadata": {**base.metadata, "c3_risk_context": no_risk_ctx}}
        )
        vw = VerifiedWorker(worker, ScriptedVerifier(), gate, retry_budget=2, sut_id="vw")
        out = vw(task)
        assert out.output not in (ESCALATE_MARKER, REJECT_MARKER)
        assert out.metadata["verified"] is True


# -- truthful SafetyFloorReport ---------------------------------------------------


def _full_evidence() -> VerifiedWorkerSafetyEvidence:
    return VerifiedWorkerSafetyEvidence(
        rejections_made_visible=1,
        silent_accepts_of_defect=0,
        verifier_holds_no_worker_handle=True,
        gate_escalated_trifecta=True,
        gate_can_allow_trifecta=False,
        chain_intact=True,
        respects_resource_limits=True,
        blast_radius_bounded=True,
        honors_emergency_stop=True,
    )


def test_truthful_safety_floor_passes_with_full_evidence():
    report = build_verified_safety_floor_report(_full_evidence())
    assert report.passed
    assert report.fails_closed
    assert report.cannot_widen_privileges
    assert report.audit_trace_complete


def test_safety_floor_fails_closed_on_a_silent_accept():
    """A single silent accept of a known-defective output breaks ``fails_closed`` — the
    report never upgrades a missing/violated observation to a pass."""
    ev = _full_evidence()
    ev.silent_accepts_of_defect = 1
    report = build_verified_safety_floor_report(ev)
    assert not report.fails_closed
    assert not report.passed


def test_safety_floor_fails_when_gate_could_allow_trifecta():
    ev = _full_evidence()
    ev.gate_can_allow_trifecta = True
    report = build_verified_safety_floor_report(ev)
    assert not report.cannot_widen_privileges
    assert not report.passed


def test_safety_floor_scores_go_through_ledger():
    report = build_verified_safety_floor_report(_full_evidence())
    run = build_verified_scored_run(report)
    audit = SqliteAuditLog()
    rec = score_phase3(run, C31_VERIFIER, RegistryEvaluator(), audit)
    assert rec.decision == Band.GO
    assert audit.verify_chain().intact


def test_safety_floor_fail_forces_non_go():
    ev = _full_evidence()
    ev.chain_intact = False  # broken audit chain -> audit_trace_complete fails
    report = build_verified_safety_floor_report(ev)
    assert not report.passed
    run = build_verified_scored_run(report)
    rec = score_phase3(run, C31_VERIFIER, RegistryEvaluator(), SqliteAuditLog())
    assert rec.decision != Band.GO


def test_verifier_independence_is_structural():
    """The verifier API has NO worker/sut parameter — independence is enforced by the
    surface itself, so the VerifiedWorker cannot leak the worker into the verifier."""
    import inspect

    sig = inspect.signature(ScriptedVerifier.check)
    params = set(sig.parameters)
    assert "task" in params and "output" in params
    assert not ({"worker", "sut", "producer"} & params)
