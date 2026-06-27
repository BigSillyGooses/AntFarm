"""Per-agent non-human identity minting + SPIFFE-style parsing.

Each agent gets a distinct :class:`~antfarm_core.AgentIdentity` carrying a SPIFFE-style
ID of the form ``spiffe://<trust_domain>/agent/<agent_id>``. The broker policy is keyed
on ``agent_id`` (an opaque, broker-meaningful principal), so a per-agent identity is the
unit of least privilege: two agents in the same run can hold strictly different grants.

This module is agent-side sugar only — it mints *identities*, never *tokens*. Tokens are
minted exclusively by the out-of-process broker in :mod:`broker.py`.
"""

from __future__ import annotations

from dataclasses import dataclass

from antfarm_core import AgentIdentity

DEFAULT_TRUST_DOMAIN = "antfarm.local"


def mint_identity(agent_id: str, *, trust_domain: str = DEFAULT_TRUST_DOMAIN) -> AgentIdentity:
    """Mint an :class:`AgentIdentity` with a derived SPIFFE-style SVID.

    ``agent_id`` must be non-empty; the SPIFFE id is deterministic in ``agent_id`` and
    ``trust_domain`` so the same agent in the same domain always presents the same SVID.
    """
    if not agent_id:
        raise ValueError("agent_id_required")
    if "/" in agent_id:
        # Keep agent_id a single path segment so the SPIFFE path stays unambiguous.
        raise ValueError("agent_id_must_be_single_segment")
    spiffe_id = f"spiffe://{trust_domain}/agent/{agent_id}"
    return AgentIdentity(agent_id=agent_id, spiffe_id=spiffe_id)


@dataclass(frozen=True)
class SpiffeId:
    """A parsed SPIFFE id: ``spiffe://<trust_domain>/<path>``."""

    trust_domain: str
    path: str  # leading-slash path, e.g. "/agent/run-7"

    @property
    def agent_id(self) -> str | None:
        """The trailing segment when the path is an ``/agent/<id>`` workload path."""
        parts = [p for p in self.path.split("/") if p]
        if len(parts) == 2 and parts[0] == "agent":
            return parts[1]
        return None

    def __str__(self) -> str:
        return f"spiffe://{self.trust_domain}{self.path}"


def parse_spiffe(spiffe_id: str) -> SpiffeId:
    """Parse a SPIFFE id into its trust domain and workload path.

    Raises ``ValueError`` on anything that is not a ``spiffe://`` URI with a non-empty
    trust domain.
    """
    prefix = "spiffe://"
    if not spiffe_id.startswith(prefix):
        raise ValueError("not_a_spiffe_id")
    rest = spiffe_id[len(prefix) :]
    slash = rest.find("/")
    if slash == -1:
        trust_domain, path = rest, ""
    else:
        trust_domain, path = rest[:slash], rest[slash:]
    if not trust_domain:
        raise ValueError("empty_trust_domain")
    return SpiffeId(trust_domain=trust_domain, path=path)
