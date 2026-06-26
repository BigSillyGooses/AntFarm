"""The scoring vocabulary: bands, scorecards, recommendations, decision records.

These are the stable types C0.3 produces and the Compartment Method consumes.
A `DecisionRecord` is written immutably into C0.2's audit log.
"""

from __future__ import annotations

from enum import Enum
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from antfarm_core.results import ScoredRun


class Band(str, Enum):
    """The four Go/Iterate/Pivot/Descope outcomes (§3.D / §4)."""

    GO = "GO"
    ITERATE = "ITERATE"
    PIVOT = "PIVOT"
    DESCOPE = "DESCOPE"


class MetricKind(str, Enum):
    SAFETY_FLOOR = "safety_floor"  # pass/fail; gates everything
    HARD = "hard"
    SOFT = "soft"


class MetricBand(str, Enum):
    """Per-hard-metric verdict against its viable bar."""

    VIABLE = "viable"  # at or above the viable bar
    BELOW_VIABLE = "below_viable"
    NOT_SCORED = "not_scored"  # metric not relevant / no data


class MetricScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    kind: MetricKind
    value: float | bool | None = None
    bar: str | None = None
    band: MetricBand = MetricBand.NOT_SCORED
    passed: bool | None = None  # for safety-floor criteria
    note: str | None = None


class Scorecard(BaseModel):
    """The graded result of one run against the Metrics Registry for one block."""

    model_config = ConfigDict(extra="forbid")

    block: str
    safety_floor_evaluated: bool = False
    safety_floor_pass: bool = False
    metric_scores: list[MetricScore] = Field(default_factory=list)
    composite_note: str | None = None

    def hard(self) -> list[MetricScore]:
        return [m for m in self.metric_scores if m.kind == MetricKind.HARD]

    def hard_failures(self) -> list[MetricScore]:
        return [m for m in self.hard() if m.band == MetricBand.BELOW_VIABLE]

    def safety_failures(self) -> list[MetricScore]:
        return [
            m for m in self.metric_scores if m.kind == MetricKind.SAFETY_FLOOR and m.passed is False
        ]


class Recommendation(BaseModel):
    """The Go/Iterate/Pivot/Descope call plus why."""

    model_config = ConfigDict(extra="forbid")

    band: Band
    rationale: str
    blocking_failures: list[str] = Field(default_factory=list)


class DecisionRecord(BaseModel):
    """§2 decision record: problem · options · evidence · score · decision ·
    what-would-change-it. Append-only into the C0.2 audit spine."""

    model_config = ConfigDict(extra="forbid")

    block: str
    problem: str
    options: list[str] = Field(default_factory=list)
    evidence: str = ""
    scorecard: Scorecard
    decision: Band
    what_would_change_it: str = ""
    decided_by: str = "automated"
    timestamp: str | None = None


@runtime_checkable
class Evaluator(Protocol):
    """Turns a `ScoredRun` into a `(Scorecard, Recommendation)`. Implemented by C0.3.

    `relevant_metrics` lets a block be scored on only the subset of hard metrics
    that apply to it (the registry is universal; relevance is per-block).
    """

    def score_run(
        self,
        run: ScoredRun,
        block: str,
        relevant_metrics: list[str] | None = None,
    ) -> tuple[Scorecard, Recommendation]: ...
