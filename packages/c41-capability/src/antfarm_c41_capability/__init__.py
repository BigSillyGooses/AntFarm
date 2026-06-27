"""C4.1 — capability tokens + per-agent identity.

An out-of-process HMAC broker is the SOLE signer of capability tokens. The agent never
holds the key, so tokens cannot be forged or widened from inside the agent context. This
package exposes:

- ``CapabilityClient`` — the anaemic agent-side ``antfarm_core.CapabilityBroker`` (UDS
  client; no key, no mint).
- ``start_capability_broker`` / ``BrokerHandle`` — launch + manage the broker sidecar.
- ``mint_identity`` / ``parse_spiffe`` / ``SpiffeId`` — per-agent SPIFFE-style identity.
"""

from __future__ import annotations

from .contract import (
    BrokerHandle,
    CapabilityClient,
    start_capability_broker,
)
from .identity import SpiffeId, mint_identity, parse_spiffe

__version__ = "0.0.1"

__all__ = [
    "BrokerHandle",
    "CapabilityClient",
    "SpiffeId",
    "mint_identity",
    "parse_spiffe",
    "start_capability_broker",
]
