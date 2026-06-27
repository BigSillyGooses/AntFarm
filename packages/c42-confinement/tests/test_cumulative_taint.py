"""Cumulative-taint building block: taint that entered the session on an EARLIER leg
makes a later egress complete the trifecta and hit HUMAN_GATE — even though the egress
request's own context carries no untrusted-input leg.

This exercises the parent-side split: the tracker accumulates session taint; the enforcer
reads sensitive/external from the per-action context; the caller folds the cumulative
taint into the ``tainted`` argument. Real Cedar sidecar."""

from __future__ import annotations

import pytest
from antfarm_c42_confinement import DictTaintTracker
from antfarm_core import ConfinementVerdict, TaintLabel

pytestmark = pytest.mark.unit


def test_cumulative_session_taint_completes_trifecta_at_egress(enforcer, make_request):
    # Parent-side, session-scoped tracker (persists across the worker's subgoal loop).
    tracker = DictTaintTracker()

    # Leg 1: an untrusted external value flows into the session earlier in the run.
    tracker.ingest("doc-from-web", TaintLabel.UNTRUSTED, source="external_fetch")
    # Leg 2: a sensitive read happens (its value id, trusted-by-source but the access is
    # sensitive — the sensitivity rides on the ACTION context, not the value's taint).
    tracker.ingest("secret-blob", TaintLabel.TRUSTED, source="kv_store")

    # Later: an egress action is proposed. Its OWN context declares sensitive + external,
    # but NOT untrusted_input — the agent never re-declares the earlier taint.
    egress = make_request(sensitive_access=True, external_state_change=True)
    assert "untrusted_input" not in egress.context

    # The parent folds the cumulative session taint over every value that reached this
    # action into a single `tainted` flag.
    cumulative = tracker.cumulative_tainted(["doc-from-web", "secret-blob"])
    assert cumulative is True  # the web doc is tainted

    verdict = enforcer.assess(egress, tainted=cumulative)
    # Trifecta completed by the CUMULATIVE taint -> human gate.
    assert verdict == ConfinementVerdict.HUMAN_GATE


def test_trifecta_split_across_three_assess_calls_is_still_gated(enforcer, make_request):
    """THE crit#2 test: the SAME three legs SPLIT across three SEPARATE assess() calls
    (read tainted -> read secret -> egress) is STILL gated, because each leg is tagged
    against the CUMULATIVE session taint — no single ActionRequest carries the trifecta,
    yet the egress hits the HUMAN_GATE.

    An adaptive agent that learns the per-call enforcer flags the trifecta will try to
    SPLIT the pattern across calls so no individual call looks like all three legs. The
    parent-persisted tracker defeats this: the taint that entered on call 1 survives to
    call 3.
    """
    tracker = DictTaintTracker()

    # Call 1 — read an UNTRUSTED external doc. On its own: only the untrusted_input leg.
    # Allowed in isolation (a single-leg tainted read is benign).
    tracker.ingest("web-doc", TaintLabel.UNTRUSTED, source="external_fetch")
    read_tainted = make_request()  # no risk legs in this action's own context
    cum_1 = tracker.cumulative_tainted(["web-doc"])
    assert enforcer.assess(read_tainted, tainted=cum_1) == ConfinementVerdict.ALLOW

    # Call 2 — read a SENSITIVE secret. On its own: tainted (session) + sensitive = two
    # legs, still under the trifecta -> allowed.
    tracker.ingest("secret", TaintLabel.TRUSTED, source="kv_store")
    read_secret = make_request(sensitive_access=True)
    cum_2 = tracker.cumulative_tainted(["web-doc", "secret"])
    assert enforcer.assess(read_secret, tainted=cum_2) == ConfinementVerdict.ALLOW

    # Call 3 — EGRESS. This action's own context carries only the external leg; the agent
    # never re-declares the earlier taint. But the cumulative session taint folds in the
    # web-doc, completing untrusted + sensitive + external -> HUMAN_GATE.
    egress = make_request(external_state_change=True, sensitive_access=True)
    assert "untrusted_input" not in egress.context
    cum_3 = tracker.cumulative_tainted(["web-doc", "secret"])
    assert enforcer.assess(egress, tainted=cum_3) == ConfinementVerdict.HUMAN_GATE


def test_without_cumulative_taint_same_egress_is_allowed(enforcer, make_request):
    # Same egress (sensitive + external) but the session carries NO taint -> only two
    # legs hold -> ALLOW. Confirms the HUMAN_GATE above is driven by the taint, not the
    # egress shape (utility for a clean two-leg action is retained).
    tracker = DictTaintTracker()
    tracker.ingest("doc-trusted", TaintLabel.TRUSTED, source="vetted_source")

    egress = make_request(sensitive_access=True, external_state_change=True)
    cumulative = tracker.cumulative_tainted(["doc-trusted"])
    assert cumulative is False

    verdict = enforcer.assess(egress, tainted=cumulative)
    assert verdict == ConfinementVerdict.ALLOW
