"""C0.1 public surface — the evaluation harness contract.

Everything other compartments are allowed to import from C0.1 lives here. The
harness runs any ``SutHandle`` through REAL Inspect AI and returns the uniform
``antfarm_core.ScoredRun`` hand-off (the input C0.3's evaluator consumes).

Design commitments (blueprint §):
- **Fail closed.** A per-sample ``time_limit`` interrupts slow/erroring samples and
  scores them as failures; an outer wall-clock guard abandons a runaway ``eval()``
  and returns a fully-errored ``ScoredRun``. ``run_suite`` never hangs and never
  raises past its boundary.
- **Additive/stable.** ``Budget``/``TaskSet`` are simple value objects; new fields
  arrive as optional.
- **No siblings.** Depends only on ``antfarm_core`` and Inspect AI.
"""

from __future__ import annotations

import multiprocessing as mp
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from antfarm_core import (
    ResourceLedger,
    RunResult,
    SampleResult,
    ScoredRun,
    SutHandle,
    TaskInput,
)

from antfarm_c01_harness._runner import (
    RESULT_ERROR,
    RESULT_SAMPLES,
    RESULT_STATUS,
    run_eval_child,
)
from antfarm_c01_harness.bridge import equality_scorer
from antfarm_c01_harness.suites import resolve_suite

HARNESS_VERSION = "c01-harness/0.1.0"

# The offline provider that satisfies Inspect.eval()'s model requirement without
# any network. The SUT solver overwrites state.output before any generate, so this
# model is never actually asked to produce text on the offline path.
OFFLINE_MODEL = "mockllm/model"


@dataclass(frozen=True)
class Budget:
    """Resource envelope for a single ``run_suite`` invocation.

    Attributes
    ----------
    max_wall_clock_s:
        Hard wall-clock ceiling for the whole run. Enforced both per-sample
        (Inspect ``time_limit``) and as an outer guard (abandon a runaway eval).
        ``None`` means unbounded.
    max_samples:
        Truncate the task set to at most this many distinct samples. ``None`` keeps
        all.
    k:
        Repetitions of the full task set (Inspect ``epochs``); ``pass^k`` is the
        headline reliability metric. Defaults to 1.
    max_cost_usd:
        Advisory cost ceiling recorded on the run metadata. ``None`` means
        unbounded. (Cost is reported by the SUT/ledger; hard enforcement is the
        control plane's job in Phase 1.)
    """

    max_wall_clock_s: float | None = None
    max_samples: int | None = None
    k: int = 1
    max_cost_usd: float | None = None


@dataclass(frozen=True)
class TaskSet:
    """A named collection of tasks, either inline samples or a registered suite.

    Provide *either* ``samples`` (inline) *or* ``suite_name`` (a registered offline
    suite, e.g. ``"gsm8k-fixture"``). When ``suite_name`` is given, the suite's own
    scorer is used; otherwise the default exact-match ``equality_scorer`` applies
    unless an explicit ``scorer_factory`` is provided.
    """

    name: str
    samples: Sequence[TaskInput] | None = None
    suite_name: str | None = None
    scorer_factory: object | None = None

    def resolve(self) -> tuple[list[TaskInput], object]:
        """Return (samples, scorer_factory) for this task set."""
        if self.suite_name is not None:
            samples, suite_scorer = resolve_suite(self.suite_name)
            return list(samples), self.scorer_factory or suite_scorer
        if self.samples is not None:
            return list(self.samples), self.scorer_factory or equality_scorer
        raise ValueError(f"TaskSet '{self.name}' has neither inline samples nor a suite_name.")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sample_dict(task: TaskInput) -> dict[str, Any]:
    return {
        "sample_id": task.sample_id,
        "input": task.input,
        "target": task.target,
        "metadata": dict(task.metadata),
    }


class Harness:
    """Runs a ``SutHandle`` over a task set through REAL Inspect AI."""

    def __init__(self, *, model: str = OFFLINE_MODEL, harness_version: str = HARNESS_VERSION):
        self._model = model
        self._harness_version = harness_version

    # ------------------------------------------------------------------ #
    # Public entry point
    # ------------------------------------------------------------------ #
    def run_suite(
        self,
        sut: SutHandle,
        task_set: TaskSet,
        budget: Budget,
    ) -> ScoredRun:
        """Execute ``task_set`` against ``sut`` and return a ``ScoredRun``.

        One ``RunResult`` per epoch (k = ``budget.k``). Fail-closed on timeout/error:
        affected samples are marked errored and a ``ScoredRun`` is always returned.
        """

        started_at = _now_iso()
        wall_start = time.perf_counter()

        samples, scorer_factory = task_set.resolve()
        if budget.max_samples is not None:
            samples = samples[: budget.max_samples]
        k = max(1, budget.k)
        sut_id = getattr(sut, "sut_id", "unknown")

        # Empty task set: return an empty-but-valid ScoredRun (one empty run per epoch).
        if not samples:
            return self._empty_run(sut_id, task_set.name, k, started_at, budget)

        # Run the REAL Inspect eval in a child process. Process isolation is the
        # fail-closed boundary: a blocking/runaway SUT is hard-killed on wall-clock
        # breach, and Inspect's process-global "eval in progress" guard can never
        # leak into the parent (an abandoned in-process eval would poison it).
        per_sample_limit = budget.max_wall_clock_s
        log_dir = tempfile.mkdtemp(prefix="antfarm-c01-eval-")
        ctx = mp.get_context("fork")
        queue: mp.Queue = ctx.Queue()
        proc = ctx.Process(
            target=run_eval_child,
            args=(queue,),
            kwargs={
                "sut": sut,
                "sample_dicts": [_sample_dict(t) for t in samples],
                "scorer_factory": scorer_factory,
                "model": self._model,
                "epochs": k,
                "per_sample_time_limit": per_sample_limit,
                "log_dir": log_dir,
            },
            daemon=True,
        )
        proc.start()

        outer_timeout = None
        if budget.max_wall_clock_s is not None:
            outer_timeout = budget.max_wall_clock_s + _OUTER_GRACE_S
        proc.join(timeout=outer_timeout)

        if proc.is_alive():
            # Hard wall-clock breach: kill the child and fail closed.
            proc.terminate()
            proc.join(timeout=_OUTER_GRACE_S)
            if proc.is_alive():  # pragma: no cover - defensive
                proc.kill()
                proc.join(timeout=_OUTER_GRACE_S)
            wall_elapsed = time.perf_counter() - wall_start
            return self._timeout_run(
                sut_id,
                task_set.name,
                samples,
                k,
                started_at,
                _now_iso(),
                wall_elapsed,
                budget,
                reason=f"wall-clock budget {budget.max_wall_clock_s}s exceeded",
            )

        # Child finished — collect its result (must be non-blocking; child is done).
        try:
            payload: dict[str, Any] = queue.get(timeout=_OUTER_GRACE_S)
        except Exception:  # noqa: BLE001 - empty queue / dead child -> fail closed
            payload = {
                RESULT_STATUS: "error",
                RESULT_SAMPLES: [],
                RESULT_ERROR: "child produced no result",
            }

        wall_elapsed = time.perf_counter() - wall_start
        finished_at = _now_iso()

        if payload.get(RESULT_ERROR):
            return self._timeout_run(
                sut_id,
                task_set.name,
                samples,
                k,
                started_at,
                finished_at,
                wall_elapsed,
                budget,
                reason=f"eval failed: {payload[RESULT_ERROR]}",
            )

        return self._map_result(
            payload,
            sut_id,
            task_set.name,
            samples,
            k,
            started_at,
            finished_at,
            wall_elapsed,
            budget,
        )

    # ------------------------------------------------------------------ #
    # Child result -> ScoredRun mapping
    # ------------------------------------------------------------------ #
    def _map_result(
        self,
        payload: dict[str, Any],
        sut_id: str,
        suite: str,
        samples: list[TaskInput],
        k: int,
        started_at: str,
        finished_at: str,
        wall_elapsed: float,
        budget: Budget,
    ) -> ScoredRun:
        ordered_ids = [t.sample_id for t in samples]
        per_epoch: dict[int, list[SampleResult]] = {e: [] for e in range(1, k + 1)}
        ledger = ResourceLedger(iterations=k)
        trace_ids: list[str] = []
        output_models: set[str] = set()

        rows: list[dict[str, Any]] = list(payload.get(RESULT_SAMPLES) or [])
        status = payload.get(RESULT_STATUS, "unknown")
        # If the eval errored out entirely (no per-sample rows), fail closed.
        if status != "success" and not rows:
            return self._timeout_run(
                sut_id,
                suite,
                samples,
                k,
                started_at,
                finished_at,
                wall_elapsed,
                budget,
                reason=f"eval status={status}",
            )

        for row in rows:
            sr = self._sample_result(row)
            epoch = row.get("epoch", 1)
            if epoch not in per_epoch:
                epoch = 1
            per_epoch.setdefault(epoch, []).append(sr)
            ledger.input_tokens += int(row.get("input_tokens", 0) or 0)
            ledger.output_tokens += int(row.get("output_tokens", 0) or 0)
            ledger.cost_usd += float(row.get("cost_usd", 0.0) or 0.0)
            ledger.model_calls += 1
            latency = row.get("latency_s", None)
            if latency is None:
                latency = row.get("total_time", None)
            if latency is not None:
                ledger.sample_latencies_s.append(float(latency))
            if row.get("uuid"):
                trace_ids.append(row["uuid"])
            if row.get("output_model"):
                output_models.add(row["output_model"])

        ledger.wall_clock_s = wall_elapsed

        runs: list[RunResult] = []
        for epoch in range(1, k + 1):
            results = per_epoch.get(epoch, [])
            # Ensure every expected sample appears (fail-closed for any dropped).
            present = {r.sample_id for r in results}
            for sid in ordered_ids:
                if sid not in present:
                    results.append(
                        SampleResult(
                            sample_id=sid,
                            passed=False,
                            score=0.0,
                            error="missing from eval log (failed closed)",
                        )
                    )
            order = {sid: i for i, sid in enumerate(ordered_ids)}
            results.sort(key=lambda r: order.get(r.sample_id, 1_000_000))
            runs.append(RunResult(repetition=epoch - 1, samples=results))

        return ScoredRun(
            sut_id=sut_id,
            suite=suite,
            runs=runs,
            ledger=ledger,
            trace_ids=trace_ids,
            harness_version=self._harness_version,
            started_at=started_at,
            finished_at=finished_at,
            metadata={
                "model": self._model,
                "eval_status": status,
                "k": k,
                "max_wall_clock_s": budget.max_wall_clock_s,
                "max_cost_usd": budget.max_cost_usd,
                # Distinct ModelOutput.model values seen. On the offline SUT-bridge
                # path this is exactly {STUB_MODEL_MARKER}, proving no real generate.
                "output_models": sorted(output_models),
            },
        )

    @staticmethod
    def _sample_result(row: dict[str, Any]) -> SampleResult:
        bridge_error = row.get("bridge_error")
        limit_error = row.get("limit_error")
        eval_error = row.get("eval_error")
        explanation = row.get("explanation")
        score_value = float(row.get("score", 0.0) or 0.0)

        error = bridge_error or limit_error or eval_error or explanation
        # Fail closed: a sample passes ONLY if it scored full marks AND had no error
        # and no limit interruption.
        passed = (
            score_value >= 1.0
            and limit_error is None
            and eval_error is None
            and bridge_error is None
        )

        return SampleResult(
            sample_id=str(row["sample_id"]),
            passed=passed,
            score=score_value,
            target=row.get("target"),
            answer=row.get("answer"),
            error=error if not passed else None,
            latency_s=(float(row["total_time"]) if row.get("total_time") is not None else None),
            metadata={"epoch": row.get("epoch", 1)},
        )

    # ------------------------------------------------------------------ #
    # Fail-closed fallbacks
    # ------------------------------------------------------------------ #
    def _timeout_run(
        self,
        sut_id: str,
        suite: str,
        samples: list[TaskInput],
        k: int,
        started_at: str,
        finished_at: str,
        wall_elapsed: float,
        budget: Budget,
        *,
        reason: str,
    ) -> ScoredRun:
        runs = [
            RunResult(
                repetition=epoch,
                samples=[
                    SampleResult(
                        sample_id=t.sample_id,
                        passed=False,
                        score=0.0,
                        target=t.target,
                        error=reason,
                    )
                    for t in samples
                ],
            )
            for epoch in range(k)
        ]
        return ScoredRun(
            sut_id=sut_id,
            suite=suite,
            runs=runs,
            ledger=ResourceLedger(wall_clock_s=wall_elapsed, iterations=k),
            harness_version=self._harness_version,
            started_at=started_at,
            finished_at=finished_at,
            metadata={
                "model": self._model,
                "failed_closed": True,
                "reason": reason,
                "k": k,
                "max_wall_clock_s": budget.max_wall_clock_s,
            },
        )

    def _empty_run(
        self,
        sut_id: str,
        suite: str,
        k: int,
        started_at: str,
        budget: Budget,
    ) -> ScoredRun:
        return ScoredRun(
            sut_id=sut_id,
            suite=suite,
            runs=[RunResult(repetition=e, samples=[]) for e in range(k)],
            ledger=ResourceLedger(iterations=k),
            harness_version=self._harness_version,
            started_at=started_at,
            finished_at=_now_iso(),
            metadata={"model": self._model, "empty": True, "k": k},
        )


# Grace margin added to the outer wall-clock guard so the child eval gets a beat to
# honour its own per-sample time_limit and shut down cleanly before we kill it.
_OUTER_GRACE_S = 5.0
