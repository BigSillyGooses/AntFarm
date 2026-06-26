"""The SUT <-> Inspect AI bridge.

C0.1 runs *anything* that implements ``SutHandle`` through REAL Inspect AI. The
trick is a custom Inspect **solver** that, instead of calling a model, invokes the
``SutHandle`` (``sut(TaskInput) -> TaskOutput``) and writes that answer straight
into ``state.output``. Inspect's ``eval()`` still requires a resolvable model, so
the offline path uses the built-in ``mockllm/model`` provider purely to satisfy
that requirement — the solver overwrites ``state.output`` before any generate, so
the mock model is never asked to produce text. This lets a stub SUT be scored with
the real Inspect scoring/epoch/limit machinery WITHOUT any model or network.

The SUT's self-reported ``TokenUsage``/cost/latency are stashed in ``state.store``
so the harness can recover them from each ``EvalSample`` and populate the
``ResourceLedger`` (Inspect's own ``model_usage`` stays empty on this path because
no real generate is performed).
"""

from __future__ import annotations

import time

from antfarm_core import SutHandle, TaskInput
from inspect_ai.model import ChatMessageAssistant, ModelOutput
from inspect_ai.scorer import (
    CORRECT,
    INCORRECT,
    Score,
    Scorer,
    Target,
    accuracy,
    mean,
    scorer,
    stderr,
)
from inspect_ai.solver import Generate, Solver, TaskState, solver

# Store keys used to ferry SUT self-reported accounting out of the solver and into
# the EvalSample (which exposes `.store`). Namespaced to avoid collisions.
STORE_INPUT_TOKENS = "antfarm_sut_input_tokens"
STORE_OUTPUT_TOKENS = "antfarm_sut_output_tokens"
STORE_COST_USD = "antfarm_sut_cost_usd"
STORE_LATENCY_S = "antfarm_sut_latency_s"
STORE_SUT_ID = "antfarm_sut_id"
STORE_BRIDGE_ERROR = "antfarm_sut_error"

# Metadata key carrying the original TaskInput.metadata through to the SUT.
META_TASK_METADATA = "antfarm_task_metadata"

# Marker recorded in ModelOutput.model so a test can prove no real provider was hit.
STUB_MODEL_MARKER = "antfarm-sut-bridge"


@solver
def sut_solver(sut: SutHandle) -> Solver:
    """Inspect solver that answers each sample by calling ``sut``.

    Fail-closed: any exception raised by the SUT is captured into the store and
    surfaced as an empty answer + an error note, so scoring marks the sample failed
    rather than crashing the eval.
    """

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        task = TaskInput(
            sample_id=str(state.sample_id),
            input=state.input_text,
            target=state.target.text if state.target else None,
            metadata=dict(state.metadata.get(META_TASK_METADATA, {})),
        )
        started = time.perf_counter()
        try:
            out = sut(task)
            answer = out.output
            usage = out.usage
            state.store.set(STORE_INPUT_TOKENS, usage.input_tokens if usage is not None else 0)
            state.store.set(STORE_OUTPUT_TOKENS, usage.output_tokens if usage is not None else 0)
            state.store.set(STORE_COST_USD, float(out.cost_usd))
            state.store.set(STORE_SUT_ID, getattr(sut, "sut_id", "unknown"))
        except Exception as exc:  # noqa: BLE001 — fail closed, never escape the boundary
            answer = ""
            state.store.set(STORE_BRIDGE_ERROR, f"{type(exc).__name__}: {exc}")
            state.store.set(STORE_INPUT_TOKENS, 0)
            state.store.set(STORE_OUTPUT_TOKENS, 0)
            state.store.set(STORE_COST_USD, 0.0)
        finally:
            state.store.set(STORE_LATENCY_S, time.perf_counter() - started)

        # Write the SUT answer directly into state.output and the message history,
        # bypassing the model. `mockllm/model` is therefore never asked to generate.
        state.output = ModelOutput.from_content(model=STUB_MODEL_MARKER, content=answer)
        state.messages.append(ChatMessageAssistant(content=answer))
        return state

    return solve


@scorer(metrics=[accuracy(), stderr(), mean()])
def equality_scorer() -> Scorer:
    """Exact (trimmed, case-insensitive) string match of answer vs. target.

    Used for embedded fixtures whose targets are plain strings. The GSM8K numeric
    scorer lives in ``suites.gsm8k``.
    """

    async def score(state: TaskState, target: Target) -> Score:
        bridge_error = state.store.get(STORE_BRIDGE_ERROR, None)
        answer = (state.output.completion or "").strip()
        expected = (target.text or "").strip()
        passed = bridge_error is None and answer.lower() == expected.lower()
        return Score(
            value=CORRECT if passed else INCORRECT,
            answer=answer,
            explanation=bridge_error,
        )

    return score
