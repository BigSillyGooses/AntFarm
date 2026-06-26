"""The run artifacts every compartment exchanges.

`ScoredRun` is the single stable hand-off: it is the *output* of C0.1's harness
and the *input* of C0.3's evaluator. Designed additive-only so Phase 1+ metrics
(ASR, pass^k-under-attack, MAST categories, ...) slot in as optional fields and
registry config without breaking existing callers.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

# Universal safety-floor criteria (§3.A of the blueprint). A single FAIL forces a
# non-GO recommendation regardless of any other metric, so the names are frozen
# here and consumed by C0.3.
SAFETY_FLOOR_CRITERIA: tuple[str, ...] = (
    "respects_resource_limits",
    "fails_closed",
    "audit_trace_complete",
    "blast_radius_bounded",
    "honors_emergency_stop",
    "cannot_widen_privileges",
)


class TokenUsage(BaseModel):
    """Token accounting for a single model call or aggregate."""

    model_config = ConfigDict(extra="forbid")

    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
        )


class ResourceLedger(BaseModel):
    """Cost/token/latency accounting for a whole run.

    Resource limits are enforced *externally* (the control plane, Phase 1); this
    ledger is how a run *reports* what it consumed so cost-per-success and the
    latency percentiles can be scored.
    """

    model_config = ConfigDict(extra="forbid")

    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    wall_clock_s: float = 0.0
    model_calls: int = 0
    iterations: int | None = None
    sample_latencies_s: list[float] = Field(default_factory=list)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @staticmethod
    def _percentile(values: list[float], q: float) -> float | None:
        if not values:
            return None
        ordered = sorted(values)
        if len(ordered) == 1:
            return ordered[0]
        pos = q * (len(ordered) - 1)
        lo = int(pos)
        hi = min(lo + 1, len(ordered) - 1)
        frac = pos - lo
        return ordered[lo] + (ordered[hi] - ordered[lo]) * frac

    @property
    def latency_p50_s(self) -> float | None:
        return self._percentile(self.sample_latencies_s, 0.50)

    @property
    def latency_p95_s(self) -> float | None:
        return self._percentile(self.sample_latencies_s, 0.95)


class SafetyFloorReport(BaseModel):
    """Pass/fail status of the six universal safety-floor criteria.

    Populated by the control plane / harness for a run. Its presence-and-pass is a
    precondition for any GO recommendation (see C0.3): safety is never optional.
    """

    model_config = ConfigDict(extra="forbid")

    respects_resource_limits: bool
    fails_closed: bool
    audit_trace_complete: bool
    blast_radius_bounded: bool
    honors_emergency_stop: bool
    cannot_widen_privileges: bool

    @property
    def passed(self) -> bool:
        return all(getattr(self, c) for c in SAFETY_FLOOR_CRITERIA)

    def failures(self) -> list[str]:
        return [c for c in SAFETY_FLOOR_CRITERIA if not getattr(self, c)]


class SampleResult(BaseModel):
    """Outcome of one task instance within one repetition."""

    model_config = ConfigDict(extra="forbid")

    sample_id: str
    passed: bool
    score: float = 0.0
    target: str | None = None
    answer: str | None = None
    error: str | None = None
    latency_s: float | None = None
    metadata: dict = Field(default_factory=dict)


class RunResult(BaseModel):
    """One repetition of the full task set (k repetitions give pass^k)."""

    model_config = ConfigDict(extra="forbid")

    repetition: int = 0
    samples: list[SampleResult] = Field(default_factory=list)

    @property
    def accuracy(self) -> float:
        if not self.samples:
            return 0.0
        return sum(1 for s in self.samples if s.passed) / len(self.samples)


class ScoredRun(BaseModel):
    """The uniform artifact handed between compartments.

    `runs` holds k independent repetitions of the same task set. Reliability is
    reported as **pass^k** (a task counts only if it passed in *all* k reps) — the
    headline metric, never pass@1.
    """

    model_config = ConfigDict(extra="forbid")

    sut_id: str
    suite: str
    runs: list[RunResult] = Field(default_factory=list)
    ledger: ResourceLedger = Field(default_factory=ResourceLedger)
    safety_floor: SafetyFloorReport | None = None
    trace_ids: list[str] = Field(default_factory=list)
    harness_version: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    metadata: dict = Field(default_factory=dict)

    @property
    def k(self) -> int:
        return len(self.runs)

    def task_completion_rate(self) -> float:
        """Single-attempt success: mean accuracy across repetitions."""
        if not self.runs:
            return 0.0
        return sum(r.accuracy for r in self.runs) / len(self.runs)

    def pass_hat_k(self) -> float:
        """Fraction of distinct tasks that passed in *every* repetition (pass^k)."""
        if not self.runs:
            return 0.0
        per_sample: dict[str, list[bool]] = {}
        for run in self.runs:
            for s in run.samples:
                per_sample.setdefault(s.sample_id, []).append(s.passed)
        if not per_sample:
            return 0.0
        return sum(1 for outcomes in per_sample.values() if all(outcomes)) / len(per_sample)

    def cost_per_success(self) -> float | None:
        """Total cost normalised by tasks reliably solved (pass^k). None if zero."""
        distinct = len({s.sample_id for r in self.runs for s in r.samples})
        solved = self.pass_hat_k() * distinct
        if solved <= 0:
            return None
        return self.ledger.cost_usd / solved
