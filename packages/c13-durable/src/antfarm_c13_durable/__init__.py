"""C1.3 — Durable / idempotent execution (journal-and-replay + external anchor).

Public surface is re-exported from :mod:`antfarm_c13_durable.contract`.
"""

from antfarm_c13_durable.contract import (
    AnchorStore,
    AnchorVerdict,
    DurableExecutor,
    IdempotencyIndex,
    compute_intent_hash,
    recover,
    verify_against_anchor,
)

__version__ = "0.0.0"

__all__ = [
    "DurableExecutor",
    "compute_intent_hash",
    "AnchorStore",
    "AnchorVerdict",
    "verify_against_anchor",
    "IdempotencyIndex",
    "recover",
]
