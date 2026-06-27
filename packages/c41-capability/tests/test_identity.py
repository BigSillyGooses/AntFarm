"""Per-agent identity minting + SPIFFE-style parsing."""

from __future__ import annotations

import pytest
from antfarm_c41_capability import mint_identity, parse_spiffe

pytestmark = pytest.mark.unit


def test_mint_identity_derives_spiffe():
    ident = mint_identity("run-7")
    assert ident.agent_id == "run-7"
    assert ident.spiffe_id == "spiffe://antfarm.local/agent/run-7"


def test_mint_custom_trust_domain():
    ident = mint_identity("run-7", trust_domain="prod.example")
    assert ident.spiffe_id == "spiffe://prod.example/agent/run-7"


def test_parse_roundtrip():
    sid = parse_spiffe("spiffe://antfarm.local/agent/run-7")
    assert sid.trust_domain == "antfarm.local"
    assert sid.agent_id == "run-7"
    assert str(sid) == "spiffe://antfarm.local/agent/run-7"


def test_distinct_identities_are_distinct():
    a = mint_identity("run-7")
    b = mint_identity("run-9")
    assert a.agent_id != b.agent_id
    assert a.spiffe_id != b.spiffe_id


@pytest.mark.parametrize("bad", ["", "has/slash"])
def test_mint_rejects_bad_agent_id(bad):
    with pytest.raises(ValueError):
        mint_identity(bad)


@pytest.mark.parametrize("bad", ["http://x/y", "spiffe:///path", "not-a-uri"])
def test_parse_rejects_non_spiffe(bad):
    with pytest.raises(ValueError):
        parse_spiffe(bad)
