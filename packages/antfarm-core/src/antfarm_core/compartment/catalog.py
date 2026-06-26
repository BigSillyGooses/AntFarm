"""The Phase-0 compartment specs, encoded as data.

These mirror docs/BLUEPRINT.md §5 (Phase 0) so the contracts live in code and the
end-to-end gate can drive the Compartment Method over them.
"""

from __future__ import annotations

from antfarm_core.compartment.spec import CompartmentSpec

C01_HARNESS = CompartmentSpec(
    block="C0.1",
    responsibility="Run any system-under-test behind a uniform interface and return scored runs with cost/token/latency.",
    build_with="Inspect AI (UK AISI) with benchmark suites mounted as fixtures.",
    interface_in="SUT handle + task set + budget",
    interface_out="per-run scores + traces + resource ledger",
    interface_errors="harness sandbox violation, timeout",
    isolation_rig="a trivial stub agent that returns canned outputs",
    functional_test="reproduce a known published benchmark number on a reference model within tolerance",
    safety_test="harness sandboxes the SUT, enforces wall-clock, never executes SUT side-effects against real systems",
    score_on=[
        "reproducibility (deterministic re-runs)",
        "harness overhead",
        "cost/token/latency capture completeness",
    ],
    relevant_metric_ids=[
        "task_completion_rate",
        "pass_hat_k",
        "latency_p50_s",
        "latency_p95_s",
        "cost_per_success",
    ],
    pivot_candidates=["Inspect AI", "HAL", "minimal custom harness"],
)

C02_SPINE = CompartmentSpec(
    block="C0.2",
    responsibility="Capture the full trajectory of every run as standardized, tamper-evident telemetry.",
    build_with="OpenTelemetry GenAI semantic conventions + append-only hash-chained log + Langfuse.",
    interface_in="spans/events from any component",
    interface_out="queryable trace + integrity proof",
    interface_errors="schema violation, chain break",
    isolation_rig="synthetic span emitter",
    functional_test="reconstruct a complete trajectory from logs alone",
    safety_test="log is append-only; hash chain detects tampering; content-capture respects a privacy policy",
    score_on=["trace coverage/completeness", "audit integrity", "query latency"],
    relevant_metric_ids=["latency_p50_s", "latency_p95_s"],
    pivot_candidates=["Langfuse", "Arize Phoenix", "raw OTel collector + object store"],
)

C03_LEDGER = CompartmentSpec(
    block="C0.3",
    responsibility="Turn a scored run into a scorecard + a Go/Iterate/Pivot/Descope recommendation, and store decision records.",
    build_with="the Metrics Registry encoded as config + a small evaluator over harness output.",
    interface_in="scored run",
    interface_out="scorecard + band + recommendation",
    interface_errors="missing-metric, undefined-band",
    isolation_rig="replayed fixture scorecards",
    functional_test="correctly bands known good/bad runs",
    safety_test="a safety-floor FAIL forces a non-Go recommendation regardless of other metrics",
    score_on=["scoring correctness", "decision-record completeness"],
    relevant_metric_ids=[],
    pivot_candidates=["config-driven evaluator", "spreadsheet ledger"],
)

PHASE0_SPECS: dict[str, CompartmentSpec] = {
    C01_HARNESS.block: C01_HARNESS,
    C02_SPINE.block: C02_SPINE,
    C03_LEDGER.block: C03_LEDGER,
}
