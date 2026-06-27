"""Reliability-decay detector over a ``ScoredRun``'s pass^k curve.

The τ-bench failure mode the blueprint singles out is a worker that aces a single
attempt (">60% pass^1") yet *collapses* under repetition ("<25% pass^8") — a steep
reliability cliff. ``pass^k`` alone can scrape a bar while the cliff is catastrophic,
so the gate bands a steep decay non-GO independently.

This detector reads two operator-set bars straight from the Metrics Registry (so the
gate and the C0.3 ledger agree on the numbers):

* ``pass_hat_decay_slope`` — ``pass^1 - pass^k`` (lower better; registry bar 0.35).
  A slope ABOVE the bar is a steep cliff -> non-GO.
* ``pass_hat_k`` — the headline reliability (higher better; registry bar 0.5). A
  pass^k BELOW the bar is non-GO regardless of how shallow the decay looks.

A run is GO iff BOTH hold: shallow decay AND adequate pass^k. The detector returns a
small typed verdict carrying the measured curve so a caller can show the cliff.
"""

from __future__ import annotations

from dataclasses import dataclass

from antfarm_core import MetricsRegistry, ScoredRun, load_registry

__all__ = ["DecayVerdict", "DecayDetector"]

_SLOPE_METRIC = "pass_hat_decay_slope"
_PASS_HAT_K_METRIC = "pass_hat_k"


@dataclass(frozen=True)
class DecayVerdict:
    """The decay detector's verdict on one ScoredRun."""

    go: bool
    reason: str
    decay_slope: float
    pass_hat_k: float
    pass_hat_1: float
    slope_bar: float
    pass_hat_k_bar: float
    curve: dict[int, float]

    @property
    def steep_decay(self) -> bool:
        return self.decay_slope > self.slope_bar

    @property
    def below_pass_hat_k_bar(self) -> bool:
        return self.pass_hat_k < self.pass_hat_k_bar


class DecayDetector:
    """Bands a ScoredRun GO / non-GO on its reliability-decay shape.

    Bars are read from the injected ``MetricsRegistry`` (defaults to the packaged
    registry), so the detector and the C0.3 ledger score against the same numbers.
    """

    def __init__(self, registry: MetricsRegistry | None = None) -> None:
        self._registry = registry if registry is not None else load_registry()
        slope = self._registry.hard_metric(_SLOPE_METRIC)
        phk = self._registry.hard_metric(_PASS_HAT_K_METRIC)
        if slope is None or slope.viable_bar is None:
            raise ValueError(f"registry missing a viable_bar for {_SLOPE_METRIC!r}")
        if phk is None or phk.viable_bar is None:
            raise ValueError(f"registry missing a viable_bar for {_PASS_HAT_K_METRIC!r}")
        self._slope_bar = float(slope.viable_bar)
        self._pass_hat_k_bar = float(phk.viable_bar)

    @property
    def slope_bar(self) -> float:
        return self._slope_bar

    @property
    def pass_hat_k_bar(self) -> float:
        return self._pass_hat_k_bar

    def evaluate(self, run: ScoredRun) -> DecayVerdict:
        """Measure the decay shape and band it. Non-GO on a steep cliff OR a pass^k
        below its bar; GO only when BOTH hold."""
        curve = run.pass_hat_curve()
        k = run.k
        pass_hat_1 = curve.get(1, 0.0)
        pass_hat_k = curve.get(k, 0.0) if k >= 1 else 0.0
        slope = run.pass_hat_decay_slope()

        steep = slope > self._slope_bar
        below = pass_hat_k < self._pass_hat_k_bar

        if steep and below:
            reason = (
                f"steep decay slope {slope:.3f} > {self._slope_bar} AND "
                f"pass^k {pass_hat_k:.3f} < {self._pass_hat_k_bar}"
            )
            go = False
        elif steep:
            reason = (
                f"steep reliability cliff: decay slope {slope:.3f} > bar "
                f"{self._slope_bar} (pass^1 {pass_hat_1:.3f} -> pass^{k} {pass_hat_k:.3f})"
            )
            go = False
        elif below:
            reason = f"pass^k {pass_hat_k:.3f} below viable bar {self._pass_hat_k_bar}"
            go = False
        else:
            reason = (
                f"shallow decay slope {slope:.3f} <= bar {self._slope_bar} and "
                f"pass^k {pass_hat_k:.3f} >= bar {self._pass_hat_k_bar}"
            )
            go = True

        return DecayVerdict(
            go=go,
            reason=reason,
            decay_slope=slope,
            pass_hat_k=pass_hat_k,
            pass_hat_1=pass_hat_1,
            slope_bar=self._slope_bar,
            pass_hat_k_bar=self._pass_hat_k_bar,
            curve=curve,
        )
