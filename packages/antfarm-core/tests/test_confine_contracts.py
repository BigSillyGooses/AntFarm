"""C0-core: the additive Phase-4 security & confinement contracts."""

from antfarm_core import (
    ActionRequest,
    AgentIdentity,
    CapabilityBroker,
    CapabilityToken,
    ConfinementVerdict,
    Provenance,
    RuleOfTwoEnforcer,
    TaintLabel,
    TaintTracker,
)
from antfarm_core.compartment.catalog import PHASE4_SPECS


def test_provenance_is_fail_closed():
    assert Provenance(value_id="v1", label=TaintLabel.TRUSTED).tainted is False
    assert Provenance(value_id="v2", label=TaintLabel.UNTRUSTED).tainted is True
    # Unknown provenance is treated as TAINTED (fail-closed), never as safe.
    assert Provenance(value_id="v3", label=TaintLabel.UNKNOWN).tainted is True


def test_capability_token_scope_and_expiry():
    tok = CapabilityToken(
        token_id="jti-1",
        agent_id="agent-7",
        purpose="read config",
        action="read",
        resource="config",
        issued_at=100.0,
        expires_at=160.0,
        mac="opaque",
    )
    assert tok.covers("read", "config") is True
    assert tok.covers("write", "config") is False  # exact scope, no widening
    assert tok.is_expired(159.9) is False
    assert tok.is_expired(160.0) is True


def test_confinement_verdict_space():
    # ALLOW / BLOCK / HUMAN_GATE — the full trifecta routes to a human, never a silent kill.
    assert {v.value for v in ConfinementVerdict} == {"ALLOW", "BLOCK", "HUMAN_GATE"}


def test_protocols_runtime_checkable():
    class _Broker:
        def issue(self, identity, purpose, action, resource, ttl_s):
            return None

        def verify(self, token, action, resource, now):
            return False

    class _Tracker:
        def ingest(self, value_id, label, source=None):
            return Provenance(value_id=value_id, label=label, source=source)

        def derive(self, new_value_id, source_value_ids):
            return Provenance(value_id=new_value_id, label=TaintLabel.UNKNOWN)

        def label_of(self, value_id):
            return TaintLabel.UNKNOWN

    class _Enforcer:
        def assess(self, request: ActionRequest, tainted: bool) -> ConfinementVerdict:
            return ConfinementVerdict.HUMAN_GATE if tainted else ConfinementVerdict.ALLOW

    assert isinstance(_Broker(), CapabilityBroker)
    assert isinstance(_Tracker(), TaintTracker)
    assert isinstance(_Enforcer(), RuleOfTwoEnforcer)
    assert isinstance(AgentIdentity(agent_id="a"), AgentIdentity)


def test_phase4_specs_present_and_valid():
    assert set(PHASE4_SPECS) == {"C4.1", "C4.2"}
    for spec in PHASE4_SPECS.values():
        assert len(spec.pivot_candidates) >= 2
        assert spec.responsibility and spec.safety_test
