"""Typed loader for the Metrics Registry (§3).

The registry is the single scoring instrument: a universal safety floor (pass/fail)
plus hard and soft metric definitions. Numeric viable-bars are **operator-set**, not
evidence-derived thresholds — the blueprint deliberately gives the instrument and
reference points, not invented numbers — so every bar is flagged `bar_kind:
operator_set` and is overridable.
"""

from __future__ import annotations

from enum import Enum
from importlib import resources
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from antfarm_core.results import SAFETY_FLOOR_CRITERIA

DEFAULT_REGISTRY_RESOURCE = "metrics_registry.yaml"


class Direction(str, Enum):
    HIGHER_BETTER = "higher_better"
    LOWER_BETTER = "lower_better"


class SafetyFloorCriterion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    description: str


class HardMetricDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    instrument: str
    direction: Direction
    viable_bar: float | None = None
    bar_kind: str = "operator_set"
    reference_point: str | None = None
    headline: bool = False
    relevant_to: list[str] = Field(default_factory=lambda: ["*"])


class SoftMetricDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    scale: str = "1-5"
    description: str | None = None


class MetricsRegistry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    safety_floor: list[SafetyFloorCriterion]
    hard_metrics: list[HardMetricDef]
    soft_metrics: list[SoftMetricDef] = Field(default_factory=list)
    bands: dict[str, str] = Field(default_factory=dict)

    def hard_metric(self, metric_id: str) -> HardMetricDef | None:
        return next((m for m in self.hard_metrics if m.id == metric_id), None)

    def headline_metric(self) -> HardMetricDef | None:
        return next((m for m in self.hard_metrics if m.headline), None)

    def validate_safety_floor(self) -> None:
        """The registry's safety floor must match the frozen criteria in `results`."""
        ids = {c.id for c in self.safety_floor}
        expected = set(SAFETY_FLOOR_CRITERIA)
        if ids != expected:
            missing = expected - ids
            extra = ids - expected
            raise ValueError(
                f"safety_floor mismatch: missing={sorted(missing)} extra={sorted(extra)}"
            )


def load_registry(path: str | Path | None = None) -> MetricsRegistry:
    """Load + validate the registry. Defaults to the packaged config."""
    if path is None:
        with (
            resources.files("antfarm_core.config")
            .joinpath(DEFAULT_REGISTRY_RESOURCE)
            .open("r", encoding="utf-8") as fh
        ):
            data = yaml.safe_load(fh)
    else:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    registry = MetricsRegistry.model_validate(data)
    registry.validate_safety_floor()
    return registry
