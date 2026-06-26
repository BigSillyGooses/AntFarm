"""C0-core: the Metrics Registry loads, validates, and matches the safety floor."""

import pytest
from antfarm_core import load_registry
from antfarm_core.metrics.registry import MetricsRegistry
from antfarm_core.results import SAFETY_FLOOR_CRITERIA


def test_registry_loads_and_safety_floor_matches_frozen_criteria():
    reg = load_registry()
    assert reg.version == 0
    assert {c.id for c in reg.safety_floor} == set(SAFETY_FLOOR_CRITERIA)


def test_headline_metric_is_pass_hat_k():
    reg = load_registry()
    hm = reg.headline_metric()
    assert hm is not None
    assert hm.id == "pass_hat_k"


def test_all_bands_described():
    reg = load_registry()
    assert set(reg.bands) >= {"GO", "ITERATE", "PIVOT", "DESCOPE"}


def test_validate_safety_floor_rejects_mismatch():
    reg = load_registry()
    reg.safety_floor.pop()  # drop one criterion
    with pytest.raises(ValueError):
        reg.validate_safety_floor()


def test_lower_better_metrics_present():
    reg = load_registry()
    asr = reg.hard_metric("attack_success_rate")
    assert asr is not None
    assert asr.direction.value == "lower_better"


def test_registry_is_a_metrics_registry():
    assert isinstance(load_registry(), MetricsRegistry)
