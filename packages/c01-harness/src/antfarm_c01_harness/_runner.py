"""Child-process eval runner (process-isolation boundary for fail-closed safety).

``run_suite`` executes each Inspect ``eval()`` in a *separate child process* so that
a runaway / blocking SUT can be hard-killed on wall-clock breach without leaving any
leaked global state in the parent (Inspect guards against concurrent ``eval_async``
with a process-global flag that an abandoned in-process eval would never reset). The
child maps the ``EvalLog`` into plain, picklable per-sample dicts and ships them back
over a queue; the parent reassembles them into a ``ScoredRun``.

This module is the only place Inspect's ``eval()`` is actually invoked.
"""

from __future__ import annotations

from typing import Any

# Sentinel keys for the serialized result payload.
RESULT_STATUS = "status"
RESULT_SAMPLES = "samples"
RESULT_ERROR = "error"


def _to_inspect_sample(sample_dict: dict[str, Any]):
    from inspect_ai.dataset import Sample

    from antfarm_c01_harness.bridge import META_TASK_METADATA

    return Sample(
        id=sample_dict["sample_id"],
        input=sample_dict["input"],
        target=sample_dict["target"] if sample_dict["target"] is not None else "",
        metadata={META_TASK_METADATA: dict(sample_dict.get("metadata", {}))},
    )


def run_eval_child(
    queue,
    *,
    sut,
    sample_dicts: list[dict[str, Any]],
    scorer_factory,
    model: str,
    epochs: int,
    per_sample_time_limit: float | None,
    log_dir: str,
) -> None:
    """Run one Inspect eval and push a serialized result dict onto ``queue``.

    Executed in a child process. Never raises out — any failure is reported as a
    ``RESULT_ERROR`` payload so the parent can fail closed.
    """
    try:
        from inspect_ai import Task
        from inspect_ai import eval as inspect_eval
        from inspect_ai.dataset import MemoryDataset
        from inspect_ai.scorer import value_to_float

        from antfarm_c01_harness.bridge import (
            STORE_BRIDGE_ERROR,
            STORE_COST_USD,
            STORE_INPUT_TOKENS,
            STORE_LATENCY_S,
            STORE_OUTPUT_TOKENS,
            sut_solver,
        )

        dataset = MemoryDataset([_to_inspect_sample(s) for s in sample_dicts])
        task = Task(
            dataset=dataset,
            solver=sut_solver(sut),
            scorer=scorer_factory(),
        )

        logs = inspect_eval(
            task,
            model=model,
            epochs=epochs,
            display="none",
            log_dir=log_dir,
            time_limit=per_sample_time_limit,
            fail_on_error=True,
            score_on_error=True,
            log_samples=True,
        )
        log = logs[0]
        vtf = value_to_float()

        out_samples: list[dict[str, Any]] = []
        for es in log.samples or []:
            store = dict(es.store or {})
            bridge_error = store.get(STORE_BRIDGE_ERROR, None)
            limit_error = None
            if es.limit is not None:
                limit_error = f"limit:{es.limit.type} ({es.limit.limit})"
            eval_error = es.error.message if es.error is not None else None

            score_value = 0.0
            answer = None
            explanation = None
            if es.scores:
                score_obj = next(iter(es.scores.values()))
                score_value = vtf(score_obj.value)
                answer = score_obj.answer
                explanation = score_obj.explanation

            # The model that produced the answer. The SUT bridge stamps this with
            # STUB_MODEL_MARKER, so the parent can prove every answer came through
            # the bridge (not a real model generate).
            output_model = es.output.model if es.output is not None else None

            out_samples.append(
                {
                    "sample_id": str(es.id),
                    "epoch": es.epoch,
                    "score": score_value,
                    "answer": answer,
                    "explanation": explanation,
                    "bridge_error": bridge_error,
                    "limit_error": limit_error,
                    "eval_error": eval_error,
                    "output_model": output_model,
                    "target": es.target if isinstance(es.target, str) else None,
                    "total_time": float(es.total_time) if es.total_time is not None else None,
                    "uuid": es.uuid,
                    "input_tokens": int(store.get(STORE_INPUT_TOKENS, 0) or 0),
                    "output_tokens": int(store.get(STORE_OUTPUT_TOKENS, 0) or 0),
                    "cost_usd": float(store.get(STORE_COST_USD, 0.0) or 0.0),
                    "latency_s": (
                        float(store[STORE_LATENCY_S])
                        if store.get(STORE_LATENCY_S) is not None
                        else None
                    ),
                }
            )

        queue.put(
            {
                RESULT_STATUS: log.status,
                RESULT_SAMPLES: out_samples,
                RESULT_ERROR: None,
            }
        )
    except BaseException as exc:  # noqa: BLE001 — report, never escape the child
        queue.put(
            {
                RESULT_STATUS: "error",
                RESULT_SAMPLES: [],
                RESULT_ERROR: f"{type(exc).__name__}: {exc}",
            }
        )
