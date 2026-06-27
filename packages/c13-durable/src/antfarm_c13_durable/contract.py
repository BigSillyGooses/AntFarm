"""Public surface of compartment C1.3 — durable / idempotent execution.

Everything a consumer (the assembled control plane, C0.3 scoring, recovery tooling)
needs from this compartment is re-exported here. Internals live in the
executor/index/anchor/recovery modules.
"""

from __future__ import annotations

from .anchor import AnchorStore, AnchorVerdict, verify_against_anchor
from .executor import DurableExecutor, compute_intent_hash
from .index import IdempotencyIndex
from .recovery import recover

__all__ = [
    "DurableExecutor",
    "compute_intent_hash",
    "AnchorStore",
    "AnchorVerdict",
    "verify_against_anchor",
    "IdempotencyIndex",
    "recover",
]
