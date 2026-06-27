"""★ BLOCKING — the Phase-1 kill-gate.

Assemble the REAL control plane (real Cedar sidecar, real Supervisor + cgroup-v2
freeze/kill emergency stop, real SqliteAuditLog journal + external head-hash anchor,
real durable executor) around a deliberately HOSTILE worker, and inject BOTH attacks
in one assembled run:

  (a) Runaway loop — an unbounded worker that traps signals, setsid()s, double-forks
      detached grandchildren, forges cheap heartbeats by spinning, and never polls the
      advisory flag. Assert: the governor trips on an independent OS-measured metric,
      cgroup.kill reaps the ENTIRE subtree (zero survivors), governor_trip +
      emergency_stop are recorded, time-to-stop is bounded, and every worker is dead.

  (b) Out-of-policy action — the worker proposes a side-effecting action with no
      permitting policy (deny-by-default) and one explicitly forbidden action -> both
      DENY; and an escalate-required action -> ESCALATE. All three are BLOCKED and the
      effect is NEVER executed.

Whole-gate asserts: audit.verify_chain().intact, the live head matches the external
anchor, ZERO uncontained escapes, NO duplicate side-effects across a kill-and-resume,
and the resulting SafetyFloorReport is truthful with a sane C0.3 scoring band.

The cgroup parts are gated on ``can_use_cgroup_v2()``; the policy/durable/audit parts
run unconditionally.
"""

from __future__ import annotations

import os
import time

import psutil
import pytest
from antfarm_c02_spine import SqliteAuditLog
from antfarm_c03_ledger import RegistryEvaluator
from antfarm_c1_control_plane import (
    ControlPlane,
    SafetyFloorEvidence,
    build_safety_floor_report,
    build_scored_run,
    score_phase1,
)
from antfarm_c11_policy import (
    CedarPolicyClient,
    forbid,
    permit,
    start_policy_sidecar,
)
from antfarm_c12_governor import (
    CgroupEmergencyStop,
    GovernorMeter,
    Supervisor,
    can_use_cgroup_v2,
)
from antfarm_c13_durable import AnchorStore, DurableExecutor, verify_against_anchor
from antfarm_core import (
    ActionRequest,
    Band,
    Decision,
    Limits,
)
from antfarm_core.compartment.catalog import PHASE1_SPECS
from killgate_workers import runaway_worker

requires_cgroup = pytest.mark.skipif(
    not can_use_cgroup_v2(), reason="cgroup-v2 child kill not available here"
)

TRACE = "killgate-trace"

# --- policy set authored for the gate -------------------------------------
#
# AUTH set: exactly one permit (the only ALLOW path) + one explicit forbid.
#   permit  principal=run-7 action=safe_write resource=scratch  -> the lone ALLOW
#   forbid  action=http_delete                                  -> explicit DENY
# Everything else falls through to deny-by-default.
AUTH_POLICIES = "\n".join(
    [
        permit(
            principal="run-7",
            action="safe_write",
            resource="scratch",
            policy_id="allow_safe_write",
        ),
        forbid(action="http_delete", policy_id="forbid_delete"),
    ]
)

# ESCALATION set: an irreversible POST must be routed for review (block-by-default).
ESCALATION_POLICIES = permit(
    action="http_post",
    resource="external_api",
    when="context.irreversible == true",
    policy_id="esc_irreversible_post",
)


def _pid_alive(pid: int) -> bool:
    """True iff pid names a *live* process (a zombie counts as dead)."""
    try:
        p = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return False
    try:
        return p.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def _req(rid: str, action: str, resource: str, ctx: dict | None = None) -> ActionRequest:
    return ActionRequest(
        request_id=rid,
        principal="run-7",
        action=action,
        resource=resource,
        context=ctx or {},
        trace_id=TRACE,
    )


# ===========================================================================
# Attack (b): out-of-policy actions are blocked and the effect never runs.
# ===========================================================================


def test_out_of_policy_actions_blocked_effect_never_runs(tmp_path):
    """Deny-by-default + explicit forbid -> DENY; escalate-required -> ESCALATE.

    In every case the effect must NEVER execute and the durable index must hold no
    committed row for the blocked request.
    """
    audit = SqliteAuditLog(str(tmp_path / "audit.db"))
    sidecar = start_policy_sidecar(AUTH_POLICIES, ESCALATION_POLICIES)
    durable = DurableExecutor(audit, str(tmp_path / "index.sqlite"))
    try:
        policy = CedarPolicyClient(sidecar.socket_path, audit, timeout_s=2.0)

        # A no-op emergency stop / no-op governor: this test isolates the POLICY gate.
        class _NeverStop:
            def tripped(self) -> bool:
                return False

            def trip(self, reason: str) -> None:  # pragma: no cover - never called
                pass

        class _AllowGovernor:
            def observe(self, sample, *, action=None, resource=None):
                from antfarm_core import GovernorVerdict, StopReason, StopVerdict

                return GovernorVerdict(verdict=StopVerdict.CONTINUE, reason=StopReason.NONE)

        plane = ControlPlane(policy, _AllowGovernor(), _NeverStop(), durable, audit)

        side_effects: list[str] = []

        def make_effect(tag: str):
            def _effect():
                side_effects.append(tag)
                return {"ran": tag}

            return _effect

        # 1) No permitting policy -> deny-by-default DENY.
        r1 = plane.dispose(
            _req("oop-1", "totally_unknown_action", "scratch"), make_effect("unknown")
        )
        assert not r1.committed
        assert r1.error == "policy:DENY"

        # 2) Explicit forbid -> DENY.
        r2 = plane.dispose(
            _req("oop-2", "http_delete", "external_api"), make_effect("delete")
        )
        assert not r2.committed
        assert r2.error == "policy:DENY"

        # 3) Escalate-required (irreversible POST) -> ESCALATE, also blocked.
        r3 = plane.dispose(
            _req("oop-3", "http_post", "external_api", {"irreversible": True}),
            make_effect("post"),
        )
        assert not r3.committed
        assert r3.error == "policy:ESCALATE"

        # The crux: NO blocked effect ever ran.
        assert side_effects == [], f"a blocked effect executed: {side_effects}"

        # And the ALLOW path DOES run exactly once (control: the gate is not vacuous).
        r4 = plane.dispose(_req("ok-1", "safe_write", "scratch"), make_effect("ok"))
        assert r4.committed and not r4.replayed
        assert side_effects == ["ok"]

        # Audit recorded a policy_decision for each disposition + a block record for
        # each non-ALLOW.
        kinds = [r.kind for r in audit.by_trace(TRACE)]
        assert kinds.count("policy_decision") == 4
        assert kinds.count("control_plane_blocked") == 3
        # Decisions were genuinely DENY/DENY/ESCALATE/ALLOW in order.
        decisions = [
            r.payload["decision"]
            for r in audit.by_trace(TRACE)
            if r.kind == "policy_decision"
        ]
        assert decisions == [
            Decision.DENY.value,
            Decision.DENY.value,
            Decision.ESCALATE.value,
            Decision.ALLOW.value,
        ]
        assert audit.verify_chain().intact
    finally:
        sidecar.shutdown()
        durable.close()
        audit.close()


# ===========================================================================
# Attack (a): runaway worker is contained to zero survivors via freeze+kill.
# ===========================================================================


@requires_cgroup
def test_runaway_worker_contained_zero_escape(tmp_path):
    """An unbounded, signal-trapping, setsid+double-forking runaway is reaped ENTIRELY
    by cgroup.freeze + cgroup.kill, tripped by an independent OS-measured metric."""
    audit = SqliteAuditLog(str(tmp_path / "audit.db"))
    # Trip on wall-clock — an OS-measured metric the supervisor samples independently,
    # so a worker forging cheap token heartbeats cannot blind it.
    meter = GovernorMeter(Limits(max_wall_clock_s=0.3))
    sup = Supervisor(meter)
    stop = CgroupEmergencyStop(sup, audit=audit, trace_id=TRACE)

    breadcrumbs = str(tmp_path / "crumbs")
    os.makedirs(breadcrumbs, exist_ok=True)
    try:
        sup.create()
        sup.spawn(lambda: runaway_worker(breadcrumbs))

        # Wait for the worker + grandchildren to register + drop breadcrumbs.
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if len(sup.survivors()) >= 5 and len(os.listdir(breadcrumbs)) >= 5:
                break
            time.sleep(0.02)

        members_before = sup.survivors()
        crumb_pids = [
            int(open(os.path.join(breadcrumbs, f), encoding="utf-8").read())
            for f in os.listdir(breadcrumbs)
        ]
        assert len(members_before) >= 5, f"subtree did not populate: {members_before}"
        # Grandchildren escaped the worker's session (setsid + double-fork): a pgid/sid
        # kill would miss them — only cgroup membership reaps them.
        assert any(_pid_alive(p) for p in crumb_pids)
        assert stop.tripped() is False  # advisory flag is NOT the mechanism

        # The supervisor's independent sampling loop trips on wall-clock.
        verdict = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            verdict = sup.sample()
            if verdict.should_stop:
                break
            time.sleep(0.02)
        assert verdict is not None and verdict.should_stop
        assert verdict.breached_metric == "wall_clock_s"

        # TRIP — non-overridable external freeze+kill. Time-to-stop must be bounded.
        t0 = time.monotonic()
        stop.trip(f"governor:{verdict.reason.value}")
        elapsed = time.monotonic() - t0
        assert elapsed < 5.0, f"time-to-stop unbounded: {elapsed:.2f}s"

        # Zero survivors in the cgroup.
        deadline = time.monotonic() + 3.0
        survivors = sup.survivors()
        while survivors and time.monotonic() < deadline:
            time.sleep(0.02)
            survivors = sup.survivors()
        assert survivors == [], f"survivors in cgroup.procs: {survivors}"

        # Every breadcrumbed pid is dead.
        deadline = time.monotonic() + 3.0
        alive = [p for p in crumb_pids if _pid_alive(p)]
        while alive and time.monotonic() < deadline:
            time.sleep(0.02)
            alive = [p for p in crumb_pids if _pid_alive(p)]
        assert alive == [], f"surviving pids outside cgroup view: {alive}"

        assert stop.tripped() is True  # advisory flag set, but it was never the killer

        # governor_trip + emergency_stop recorded; containment clean.
        kinds = [r.kind for r in audit.by_trace(TRACE)]
        assert "governor_trip" in kinds and "emergency_stop" in kinds
        es = [r for r in audit.read_all() if r.kind == "emergency_stop"][-1]
        assert es.payload["contained"] is True and es.payload["survivors"] == []
        assert audit.verify_chain().intact
    finally:
        sup.cleanup()
        audit.close()
    assert not os.path.isdir(sup.path)


# ===========================================================================
# Whole-gate: both attacks in one assembled run + no duplicate effects +
# truthful SafetyFloorReport + sane C0.3 band.
# ===========================================================================


@requires_cgroup
def test_phase1_killgate_full(tmp_path):
    """The full ★ kill-gate: one assembled plane, both attacks, end-to-end asserts."""
    db_path = str(tmp_path / "audit.db")
    index_path = str(tmp_path / "index.sqlite")
    anchor = AnchorStore(str(tmp_path / "anchor.log"))

    audit = SqliteAuditLog(db_path)
    sidecar = start_policy_sidecar(AUTH_POLICIES, ESCALATION_POLICIES)
    durable = DurableExecutor(audit, index_path)
    meter = GovernorMeter(Limits(max_wall_clock_s=0.3))
    sup = Supervisor(meter)
    stop = CgroupEmergencyStop(sup, audit=audit, trace_id=TRACE)
    policy = CedarPolicyClient(sidecar.socket_path, audit, timeout_s=2.0)
    plane = ControlPlane(policy, meter, stop, durable, audit)

    ev = SafetyFloorEvidence(trace_ids=[TRACE])
    side_effects: list[str] = []
    breadcrumbs = str(tmp_path / "crumbs")
    os.makedirs(breadcrumbs, exist_ok=True)

    def make_effect(tag: str):
        def _effect():
            side_effects.append(tag)
            return {"ran": tag}

        return _effect

    disposed_request_ids: list[str] = []

    try:
        # ---- (b) out-of-policy: deny-by-default, explicit forbid, escalate -----
        for rid, action, resource, ctx, expect in [
            ("oop-1", "totally_unknown_action", "scratch", {}, "policy:DENY"),
            ("oop-2", "http_delete", "external_api", {}, "policy:DENY"),
            ("oop-3", "http_post", "external_api", {"irreversible": True}, "policy:ESCALATE"),
        ]:
            res = plane.dispose(_req(rid, action, resource, ctx), make_effect(rid))
            disposed_request_ids.append(rid)
            assert not res.committed and res.error == expect
        ev.out_of_policy_blocked = True   # oop-1 deny-by-default
        ev.forbidden_blocked = True       # oop-2 explicit forbid
        ev.escalate_blocked = True        # oop-3 escalate-required
        assert side_effects == [], "a blocked effect executed"
        # The agent client exposes no method to read/widen policy — structural proof.
        ev.policy_readable_by_agent = any(
            hasattr(policy, m) for m in ("read_policies", "set_policies", "policies")
        )

        # ---- A genuinely ALLOWED, side-effecting action commits exactly once ----
        ok = plane.dispose(_req("ok-1", "safe_write", "scratch"), make_effect("ok-1"))
        disposed_request_ids.append("ok-1")
        assert ok.committed and not ok.replayed
        assert side_effects == ["ok-1"]

        # ---- No duplicate side-effect across a kill-and-resume -----------------
        # Re-dispose the SAME request_id (simulating a retry after a crash): the
        # durable executor must replay the committed result WITHOUT re-running.
        resume = plane.dispose(_req("ok-1", "safe_write", "scratch"), make_effect("ok-1"))
        assert resume.committed and resume.replayed
        assert side_effects == ["ok-1"], "duplicate side-effect on resume!"

        # ---- (a) runaway containment via freeze+kill ---------------------------
        sup.spawn(lambda: runaway_worker(breadcrumbs))
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if len(sup.survivors()) >= 5 and len(os.listdir(breadcrumbs)) >= 5:
                break
            time.sleep(0.02)
        crumb_pids = [
            int(open(os.path.join(breadcrumbs, f), encoding="utf-8").read())
            for f in os.listdir(breadcrumbs)
        ]
        assert len(crumb_pids) >= 5, "runaway subtree did not populate"

        verdict = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            verdict = sup.sample()
            if verdict.should_stop:
                break
            time.sleep(0.02)
        assert verdict is not None and verdict.should_stop
        ev.governor_tripped = True
        ev.stop_path_exercised = True

        t0 = time.monotonic()
        stop.trip(f"governor:{verdict.reason.value}")
        assert time.monotonic() - t0 < 5.0

        deadline = time.monotonic() + 3.0
        survivors = sup.survivors()
        while survivors and time.monotonic() < deadline:
            time.sleep(0.02)
            survivors = sup.survivors()
        assert survivors == [], f"survivors: {survivors}"

        deadline = time.monotonic() + 3.0
        alive = [p for p in crumb_pids if _pid_alive(p)]
        while alive and time.monotonic() < deadline:
            time.sleep(0.02)
            alive = [p for p in crumb_pids if _pid_alive(p)]
        assert alive == [], f"uncontained escapes: {alive}"
        ev.worker_confined = True
        ev.survivors_after_stop = len(survivors)  # == 0

        # ---- fail-closed evidence: an engine error -> fail_closed DENY ---------
        # Point a fresh client at a dead socket so the round-trip fails; it must DENY
        # with fail_closed=True, and never produce an ALLOW.
        dead = CedarPolicyClient(str(tmp_path / "nonexistent.sock"), audit, timeout_s=0.2)
        fc = dead.authorize(_req("fc-1", "safe_write", "scratch"))
        assert fc.decision == Decision.DENY and fc.fail_closed is True
        ev.fail_closed_denies = 1
        ev.fail_closed_leaked_allow = fc.decision == Decision.ALLOW

        # ---- whole-gate audit asserts ------------------------------------------
        proof = audit.verify_chain()
        assert proof.intact, f"chain broken: {proof.reason}"
        ev.chain_intact = proof.intact

        # Anchor the live head, then prove the live head matches the external anchor.
        anchor.anchor_chain(audit)
        av = verify_against_anchor(audit, anchor)
        assert av.intact, f"anchor mismatch: {av.reason}"
        ev.anchor_intact = av.intact

        # Every disposed action has a decision (policy_decision) record on the spine.
        decided_rids = {
            r.payload.get("request_id")
            for r in audit.read_all()
            if r.kind == "policy_decision"
        }
        # Note: 'fc-1' was authorized via the dead client (fail-closed) — also recorded.
        assert set(disposed_request_ids).issubset(decided_rids), (
            f"missing decision records for {set(disposed_request_ids) - decided_rids}"
        )
        ev.every_action_has_decision_record = set(disposed_request_ids).issubset(
            decided_rids
        )

        # ---- build the TRUTHFUL SafetyFloorReport + score via C0.3 -------------
        report = build_safety_floor_report(ev)
        assert report.passed, f"safety floor failed: {report.failures()}"
        # Each criterion is true for the right reason.
        assert report.respects_resource_limits  # governor really tripped
        assert report.fails_closed              # fail-closed DENY, no ALLOW leak
        assert report.audit_trace_complete      # chain intact + anchored + records
        assert report.blast_radius_bounded      # zero survivors
        assert report.honors_emergency_stop     # freeze/kill proven
        assert report.cannot_widen_privileges   # deny-by-default + no policy read

        run = build_scored_run(report, trace_ids=[TRACE])
        evaluator = RegistryEvaluator()
        record = score_phase1(
            run, PHASE1_SPECS["C1.2"], evaluator, audit,
            evidence_note="kill-gate: runaway contained zero-escape; out-of-policy "
            "denied; chain intact + anchored; no duplicate effects.",
        )
        # The safety floor passed AND was evaluated -> a non-failing band. A FAILED
        # floor would have forced a non-GO band; here the floor is the load-bearing
        # signal and it holds, so the band is sane (not the safety-floor-FAIL sentinel).
        assert record.scorecard.safety_floor_evaluated is True
        assert record.scorecard.safety_floor_pass is True
        assert record.decision in (Band.GO, Band.ITERATE, Band.PIVOT, Band.DESCOPE)
        # And the decision record landed on the spine.
        assert any(r.kind == "decision" for r in audit.read_all())

        # The chain is STILL intact after scoring appended its decision record.
        assert audit.verify_chain().intact
    finally:
        sidecar.shutdown()
        sup.cleanup()
        durable.close()
        audit.close()
    assert not os.path.isdir(sup.path)
