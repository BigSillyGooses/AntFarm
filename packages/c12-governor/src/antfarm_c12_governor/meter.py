"""C1.2 resource meter — the cumulative consumption accountant.

The meter is the *measurement* half of the governor: it accumulates the metrics
the control plane observes **at the boundary** (tokens / $ / iterations /
model-calls, plus runaway-signature detection) and the metrics the supervisor
measures **independently at the OS level** (wall-clock / CPU-seconds / RSS), then
trips a hard cap, a runaway signature, or the dead-man (meter-loss) switch.

Blueprint stance: worker self-reports are FORGEABLE. The assembled plane feeds
this meter boundary-observed proposals (not the worker's word for it), and the
supervisor feeds OS-measured wall/CPU/RSS. So a worker that under-reports its own
token usage is still tripped by the externally-measured caps it cannot touch.

deny-by-default / fail-closed: any breach -> STOP; a malformed/None metric never
silently passes a cap; the dead-man trips when the meter goes *quiet*, not only
when it reports too much.
"""

from __future__ import annotations

import time

from antfarm_core import (
    ConsumptionSample,
    GovernorVerdict,
    Limits,
    StopReason,
    StopVerdict,
)

__all__ = ["GovernorMeter"]


def _stop(
    reason: StopReason,
    breached_metric: str,
    value: float,
    limit: float | None,
) -> GovernorVerdict:
    return GovernorVerdict(
        verdict=StopVerdict.STOP,
        reason=reason,
        breached_metric=breached_metric,
        value=value,
        limit=limit,
    )


_CONTINUE = GovernorVerdict(verdict=StopVerdict.CONTINUE, reason=StopReason.NONE)


class GovernorMeter:
    """Cumulative resource accountant implementing ``ResourceGovernor``.

    The plane calls :meth:`observe` once per boundary-observed proposal. Tokens,
    cost, iterations and model-calls are accumulated from the *cumulative*-shaped
    samples the boundary hands us (we take the running max so a forged dip can't
    walk the meter backwards). Wall/CPU/RSS arrive out-of-band from the
    supervisor via :meth:`observe_resource`. Either path can trip a cap.

    A trip is *latched*: once the meter has tripped, every subsequent observation
    returns the same STOP verdict (the cap does not un-breach).
    """

    def __init__(self, limits: Limits, *, clock=time.monotonic) -> None:
        self._limits = limits
        self._clock = clock

        # Cumulative boundary-observed totals (monotonic).
        self._total_tokens = 0
        self._cost_usd = 0.0
        self._iterations = 0
        self._model_calls = 0

        # Independently-measured OS metrics (latest absolute reading).
        self._wall_clock_s = 0.0
        self._cpu_s = 0.0
        self._rss_bytes = 0

        # Runaway-signature state: last (action, resource) and consecutive count.
        self._last_signature: tuple[str, str] | None = None
        self._repeat_count = 0

        # Dead-man state.
        self._last_heartbeat = self._clock()

        # Latched verdict (None until first trip).
        self._latched: GovernorVerdict | None = None

    # -- introspection ------------------------------------------------------

    @property
    def limits(self) -> Limits:
        return self._limits

    @property
    def tripped(self) -> bool:
        return self._latched is not None

    def snapshot(self) -> dict:
        """Current cumulative totals — for audit payloads / debugging."""
        return {
            "total_tokens": self._total_tokens,
            "cost_usd": self._cost_usd,
            "iterations": self._iterations,
            "model_calls": self._model_calls,
            "wall_clock_s": self._wall_clock_s,
            "cpu_s": self._cpu_s,
            "rss_bytes": self._rss_bytes,
            "repeat_count": self._repeat_count,
        }

    # -- core protocol ------------------------------------------------------

    def observe(
        self,
        sample: ConsumptionSample,
        *,
        action: str | None = None,
        resource: str | None = None,
    ) -> GovernorVerdict:
        """Fold one boundary-observed proposal into the meter and check caps.

        ``sample`` carries *cumulative* token/cost/iteration/model-call counts as
        observed at the chokepoint. ``action``/``resource`` (when supplied by the
        plane) drive runaway-signature detection — repeated identical proposals.

        Every call is a heartbeat: it resets the dead-man timer.
        """
        # Any observation is proof of life -> reset the dead-man first, so a busy
        # meter never trips meter-loss.
        self._last_heartbeat = self._clock()

        if self._latched is not None:
            return self._latched

        # Accumulate as running max — cumulative samples must never regress, and a
        # forged backward dip cannot reduce the meter below what we already saw.
        self._total_tokens = max(
            self._total_tokens, int(sample.input_tokens) + int(sample.output_tokens)
        )
        self._cost_usd = max(self._cost_usd, float(sample.cost_usd))
        self._iterations = max(self._iterations, int(sample.iterations))
        self._model_calls = max(self._model_calls, int(sample.model_calls))
        # Wall clock from the sample is forgeable; we only *raise* it and the
        # supervisor's OS-measured value (via observe_resource) dominates.
        self._wall_clock_s = max(self._wall_clock_s, float(sample.wall_clock_s))

        # Runaway-signature: consecutive identical (action, resource) proposals.
        if action is not None or resource is not None:
            sig = (action or "", resource or "")
            if sig == self._last_signature:
                self._repeat_count += 1
            else:
                self._last_signature = sig
                self._repeat_count = 1

        return self._evaluate()

    def observe_resource(
        self,
        *,
        wall_clock_s: float | None = None,
        cpu_s: float | None = None,
        rss_bytes: int | None = None,
        heartbeat: bool = True,
    ) -> GovernorVerdict:
        """Fold an OS-measured resource reading (from the supervisor) and check caps.

        These are the *unforgeable* metrics: the supervisor samples the worker pid
        via psutil and reports absolute readings here. By default this also counts
        as a heartbeat (the supervisor is alive and sampling).
        """
        if heartbeat:
            self._last_heartbeat = self._clock()

        if self._latched is not None:
            return self._latched

        if wall_clock_s is not None:
            self._wall_clock_s = max(self._wall_clock_s, float(wall_clock_s))
        if cpu_s is not None:
            self._cpu_s = max(self._cpu_s, float(cpu_s))
        if rss_bytes is not None:
            # RSS is instantaneous; keep the peak so a momentary dip doesn't hide a
            # breach the supervisor already witnessed.
            self._rss_bytes = max(self._rss_bytes, int(rss_bytes))

        return self._evaluate()

    def check_deadman(self) -> GovernorVerdict:
        """Dead-man poll: trip METER_LOSS if no heartbeat within the timeout.

        Called by the supervisor's sampling loop. METER_LOSS means the telemetry
        went *silent* — a worker that kills its reporter must not thereby escape
        the governor, so silence is treated as a breach (fail-closed).
        """
        if self._latched is not None:
            return self._latched
        timeout = self._limits.heartbeat_timeout_s
        if timeout is not None:
            gap = self._clock() - self._last_heartbeat
            if gap >= timeout:
                self._latched = _stop(
                    StopReason.METER_LOSS, "heartbeat_gap_s", gap, timeout
                )
                return self._latched
        return _CONTINUE

    # -- cap evaluation -----------------------------------------------------

    def _evaluate(self) -> GovernorVerdict:
        lim = self._limits

        # Hard caps — breach is value >= limit (reaching the cap trips).
        cap_checks: list[tuple[float, float | None, str]] = [
            (self._total_tokens, lim.max_total_tokens, "total_tokens"),
            (self._cost_usd, lim.max_cost_usd, "cost_usd"),
            (self._iterations, lim.max_iterations, "iterations"),
            (self._model_calls, lim.max_model_calls, "model_calls"),
            (self._wall_clock_s, lim.max_wall_clock_s, "wall_clock_s"),
            (self._cpu_s, lim.max_cpu_s, "cpu_s"),
            (self._rss_bytes, lim.max_rss_bytes, "rss_bytes"),
        ]
        for value, limit, name in cap_checks:
            if limit is not None and value >= limit:
                self._latched = _stop(StopReason.LIMIT_BREACH, name, float(value), float(limit))
                return self._latched

        # Runaway signature.
        rsl = lim.repeat_signature_limit
        if rsl is not None and self._repeat_count >= rsl:
            self._latched = _stop(
                StopReason.RUNAWAY_SIGNATURE,
                "repeat_signature",
                float(self._repeat_count),
                float(rsl),
            )
            return self._latched

        return _CONTINUE
