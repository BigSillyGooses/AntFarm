"""C0.3 — Metrics registry & scoring ledger (Go/Iterate/Pivot/Descope).

Public surface is re-exported from :mod:`antfarm_c03_ledger.contract`.
"""

from .contract import (
    SAFETY_NOT_EVALUATED,
    MissingMetricError,
    RegistryEvaluator,
    recommend,
)

__version__ = "0.0.0"

__all__ = [
    "RegistryEvaluator",
    "recommend",
    "MissingMetricError",
    "SAFETY_NOT_EVALUATED",
]
