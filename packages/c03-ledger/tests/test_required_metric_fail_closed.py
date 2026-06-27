"""Regression: an explicitly-REQUIRED metric with no measured value must FAIL CLOSED.

The C0.3 evaluator banded a requested metric whose value was missing as NOT_SCORED, which
the recommender does not treat as blocking — so a gate that named a required metric could
pass vacuously on absent evidence (e.g. a Phase-3 lift gate recommending GO on zero
measured reliability_lift). A required metric with no value must block GO.

The companion invariant (a metric with a VALUE but no viable_bar stays NOT_SCORED and does
NOT block) is asserted by test_evaluator.test_no_bar_metric_is_not_scored_and_never_blocks.
"""

from __future__ import annotations

import pytest
from antfarm_c03_ledger import RegistryEvaluator
from antfarm_core import Band, MetricBand

from .conftest import all_pass_safety, make_run

pytestmark = pytest.mark.unit


def test_required_metric_missing_value_blocks_go():
    # safety all-pass, but reliability_lift is NOT on the run's metadata (unmeasured).
    run = make_run(passed=True, safety=all_pass_safety())
    sc, rec = RegistryEvaluator().score_run(run, "C3.1", relevant_metrics=["reliability_lift"])

    score = next(s for s in sc.hard() if s.name == "reliability_lift")
    assert score.value is None
    assert score.band == MetricBand.BELOW_VIABLE  # fail-closed, NOT NOT_SCORED
    assert rec.band != Band.GO
    assert "reliability_lift" in rec.blocking_failures


def test_default_path_missing_metric_is_simply_absent_not_blocking():
    # relevant_metrics=None: an unmeasured metric is not required, so it doesn't appear
    # and cannot block — the fail-closed rule only applies to EXPLICITLY required metrics.
    run = make_run(passed=True, safety=all_pass_safety())
    sc, _ = RegistryEvaluator().score_run(run, "C0.3", relevant_metrics=None)
    assert "reliability_lift" not in {s.name for s in sc.hard()}
