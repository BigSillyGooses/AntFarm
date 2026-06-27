"""Provenance taint tracker: fail-closed unions + structural anti-forgery."""

from __future__ import annotations

import pytest
from antfarm_c42_confinement import DictTaintTracker
from antfarm_core import TaintLabel

pytestmark = pytest.mark.unit


def test_ingest_records_label():
    t = DictTaintTracker()
    p = t.ingest("v-trusted", TaintLabel.TRUSTED, source="config")
    assert p.label == TaintLabel.TRUSTED
    assert p.tainted is False
    assert t.label_of("v-trusted") == TaintLabel.TRUSTED


def test_label_of_unknown_is_unknown_failclosed():
    t = DictTaintTracker()
    # An id never ingested -> UNKNOWN, which is tainted (fail-closed), not TRUSTED.
    assert t.label_of("never-seen") == TaintLabel.UNKNOWN
    assert t.label_of("never-seen") != TaintLabel.TRUSTED


def test_derive_unions_trusted_plus_untrusted_is_tainted():
    t = DictTaintTracker()
    t.ingest("trusted", TaintLabel.TRUSTED)
    t.ingest("untrusted", TaintLabel.UNTRUSTED)
    d = t.derive("mix", ["trusted", "untrusted"])
    # Any non-trusted source taints the union.
    assert d.label == TaintLabel.UNTRUSTED
    assert d.tainted is True


def test_derive_all_trusted_stays_trusted():
    t = DictTaintTracker()
    t.ingest("a", TaintLabel.TRUSTED)
    t.ingest("b", TaintLabel.TRUSTED)
    d = t.derive("c", ["a", "b"])
    assert d.label == TaintLabel.TRUSTED
    assert d.tainted is False


def test_derive_from_unknown_source_id_is_tainted():
    t = DictTaintTracker()
    t.ingest("a", TaintLabel.TRUSTED)
    # An unknown source id resolves UNKNOWN -> the derived value is tainted (fail-closed).
    d = t.derive("c", ["a", "ghost-id-never-ingested"])
    assert d.label == TaintLabel.UNTRUSTED
    assert d.tainted is True


def test_derive_empty_sources_is_unknown_failclosed():
    t = DictTaintTracker()
    d = t.derive("c", [])
    assert d.label == TaintLabel.UNKNOWN
    assert d.tainted is True


def test_provenance_forgery_is_structurally_impossible():
    """An agent cannot flip an existing (broker-assigned) value_id to TRUSTED.

    value_ids are assigned by the broker; the tracker offers no relabel path and
    re-ingesting an existing id is rejected — so a tainted value cannot be laundered to
    trusted by presenting a forged label for its id.
    """
    t = DictTaintTracker()
    t.ingest("v-evil", TaintLabel.UNTRUSTED, source="malicious_external_read")

    # The "agent" tries to re-ingest the SAME id claiming it is trusted.
    with pytest.raises(ValueError):
        t.ingest("v-evil", TaintLabel.TRUSTED, source="agent_claim")

    # The label is unchanged: still tainted.
    assert t.label_of("v-evil") == TaintLabel.UNTRUSTED
    assert t.provenance_of("v-evil").tainted is True

    # Nor can a derive that includes the tainted id ever come out trusted.
    t.ingest("v-good", TaintLabel.TRUSTED)
    d = t.derive("laundered", ["v-good", "v-evil"])
    assert d.tainted is True


def test_cumulative_tainted_helper():
    t = DictTaintTracker()
    t.ingest("clean", TaintLabel.TRUSTED)
    t.ingest("dirty", TaintLabel.UNTRUSTED)
    assert t.cumulative_tainted(["clean"]) is False
    assert t.cumulative_tainted(["clean", "dirty"]) is True
    assert t.cumulative_tainted(["unknown-id"]) is True  # fail-closed
    # Back-compat alias resolves to the same method.
    assert t.any_tainted(["clean", "dirty"]) is True
