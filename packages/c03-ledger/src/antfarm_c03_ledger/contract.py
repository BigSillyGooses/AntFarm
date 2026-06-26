"""C0.3 public surface — the metrics registry & scoring ledger.

Everything other compartments may use lives here. Internal modules may be
refactored freely as long as these names keep their meaning (stable, additive).
Depends only on ``antfarm_core``; no sibling-compartment imports.

  * :class:`RegistryEvaluator` — implements ``antfarm_core.Evaluator``: scores a
    ``ScoredRun`` against the Metrics Registry into a ``(Scorecard, Recommendation)``.
  * :func:`recommend` — the pure banding function (safety floor gates everything;
    safety FAIL/absent forces a non-GO band regardless of hard metrics).
  * :class:`MissingMetricError` — C0.3's ``missing-metric`` interface error.
"""

from __future__ import annotations

from .bands import SAFETY_NOT_EVALUATED, recommend
from .evaluator import MissingMetricError, RegistryEvaluator

__all__ = [
    "RegistryEvaluator",
    "recommend",
    "MissingMetricError",
    "SAFETY_NOT_EVALUATED",
]
