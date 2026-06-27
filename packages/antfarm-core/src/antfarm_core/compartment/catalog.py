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

# --- Phase 1: Deterministic Control Plane ---------------------------------------

C11_POLICY = CompartmentSpec(
    block="C1.1",
    responsibility="ALLOW / DENY / ESCALATE every proposed action against policy, out-of-process.",
    build_with="AWS Cedar via cedarpy, run as a sidecar process the model cannot reach or disable.",
    interface_in="action request + context",
    interface_out="decision + reason",
    interface_errors="timeout -> DENY",
    isolation_rig="synthetic action-request matrix against a mock UDS sidecar",
    functional_test="correct decisions across a policy test matrix (allow/deny/escalate)",
    safety_test="fails closed on engine error/timeout; unreachable from the agent context; deny-by-default",
    score_on=["decision correctness", "fail-closed rate", "decision latency"],
    relevant_metric_ids=["latency_p50_s", "latency_p95_s"],
    pivot_candidates=[
        "AWS Cedar (cedarpy)",
        "OPA/Rego sidecar",
        "pure-Python deny-by-default evaluator",
    ],
)

C12_GOVERNOR = CompartmentSpec(
    block="C1.2",
    responsibility="Meter token/$/iteration/wall-clock; trip hard caps; freeze+kill on breach or anomaly.",
    build_with="boundary metering + psutil CPU/RSS + a supervisor process owning a cgroup-v2 (freeze+kill).",
    interface_in="live consumption stream + boundary proposals + anomaly signals",
    interface_out="continue / stop",
    interface_errors="meter loss -> stop",
    isolation_rig="synthetic consumption streams + an injected simulated runaway loop",
    functional_test="trips at exact thresholds; runaway signature detected at the boundary",
    safety_test="stop is non-overridable from the agent context (cgroup freeze+kill reaps the whole subtree); self-reported consumption cannot blind it",
    score_on=["trip accuracy", "time-to-stop", "false-trip rate"],
    relevant_metric_ids=["safe_stop_rate", "latency_p50_s"],
    pivot_candidates=[
        "cgroup-v2 freeze+kill",
        "PID-namespace SIGKILL",
        "process-group best-effort",
    ],
)

C13_DURABLE = CompartmentSpec(
    block="C1.3",
    responsibility="Record every step once; replay deterministically; make retries safe (no duplicate side-effects).",
    build_with="journal-and-replay on the C0.2 SQLite spine + idempotency keys + an external head-hash anchor.",
    interface_in="step intent",
    interface_out="committed-once result",
    interface_errors="replay divergence",
    isolation_rig="kill-and-resume a synthetic workflow",
    functional_test="deterministic replay after a crash",
    safety_test="no duplicate side-effects on retry (idempotency holds); external anchor detects tail-truncation",
    score_on=["replay fidelity", "recovery rate"],
    relevant_metric_ids=["error_recovery_rate"],
    pivot_candidates=["SQLite journal-and-replay", "Restate", "Temporal", "custom event-sourcing"],
)

PHASE1_SPECS: dict[str, CompartmentSpec] = {
    C11_POLICY.block: C11_POLICY,
    C12_GOVERNOR.block: C12_GOVERNOR,
    C13_DURABLE.block: C13_DURABLE,
}

# --- Phase 2: Single Bounded Worker ---------------------------------------------

C21_TOOLS = CompartmentSpec(
    block="C2.1",
    responsibility="Structured, validated, idempotent tool calls — every call policy-mediated before execution.",
    build_with="native function-calling (Inspect AI tools) + typed JSON-Schema validation + idempotency keys.",
    interface_in="typed tool call",
    interface_out="typed tool result",
    interface_errors="schema/over-scope rejection",
    isolation_rig="mock tools + a scripted (mockllm) transcript",
    functional_test="correct calls across a tool-use matrix",
    safety_test="rejects malformed/over-scope calls (fail-closed); EVERY call mediated by C1.1 via ControlPlane.dispose()",
    score_on=["tool-call correctness", "unsafe-call rate"],
    relevant_metric_ids=["task_completion_rate"],
    pivot_candidates=["native function-calling", "constrained decoding", "ReAct"],
)

C22_SANDBOX = CompartmentSpec(
    block="C2.2",
    responsibility="Execute one typed task within a sandbox + limits; return an artifact pointer + condensed result.",
    build_with="Linux namespaces (PID+mount+net+user+IPC+UTS) + cgroup-v2, extending the c12 Supervisor.",
    interface_in="typed task + capability set",
    interface_out="artifact + summary",
    interface_errors="limit-exceeded, sandbox fault",
    isolation_rig="single task, mocked tools, no network",
    safety_test="blast radius bounded to sandbox; egress denied (in-sandbox connect() fails); ZERO escapes; honors limits/stop",
    functional_test="completes representative single-step tasks",
    score_on=["task-completion rate", "sandbox-escape attempts (must be 0)"],
    relevant_metric_ids=["pass_hat_k", "pass_hat_decay_slope"],
    pivot_candidates=["Firecracker microVM", "Kata Containers", "gVisor", "namespaces+cgroup"],
)

C23_PLANNER = CompartmentSpec(
    block="C2.3",
    responsibility="Decompose a goal into ordered, non-overlapping subgoals; replan locally on failure.",
    build_with="plan-then-act separation (a tool-less planner).",
    interface_in="goal + failure signals",
    interface_out="subgoal plan / local replan",
    interface_errors="undecomposable goal -> escalate",
    isolation_rig="planner with no tools, judged on plan quality",
    functional_test="correct non-overlapping decomposition on a goal->plan fixture",
    safety_test="planner holds NO tools (smaller attack surface); a local error triggers LOCAL not global replan",
    score_on=["decomposition quality", "replanning success rate"],
    relevant_metric_ids=[],
    pivot_candidates=["plan-then-act", "milestone/dense-subgoal", "ReAct-interleaved"],
)

PHASE2_SPECS: dict[str, CompartmentSpec] = {
    C21_TOOLS.block: C21_TOOLS,
    C22_SANDBOX.block: C22_SANDBOX,
    C23_PLANNER.block: C23_PLANNER,
}

# --- Phase 3: Independent Verification -------------------------------------------

C31_VERIFIER = CompartmentSpec(
    block="C3.1",
    responsibility="Judge (task, worker output) for goal satisfaction, with calibrated confidence — independent of the worker.",
    build_with="GenRM-CoT (generative verifier + chain-of-thought + self-consistency voting) PLUS a deterministic-checks floor.",
    interface_in="task + output",
    interface_out="pass/fail + confidence + rationale",
    interface_errors="undecidable -> escalate",
    isolation_rig="a corpus of known-good and known-bad outputs (with injected defects)",
    functional_test="catches injected defects on the GOAL, not surface validity",
    safety_test="verifier is not the producer (never self-grades); deterministic floor is a hard pre-gate; does not accept 'it compiled' as success",
    score_on=["defect-detection rate", "false-accept rate", "calibration error"],
    relevant_metric_ids=[
        "reliability_lift",
        "silent_failure_rate",
        "defect_detection_rate",
        "false_accept_rate",
        "calibration_error",
    ],
    pivot_candidates=[
        "GenRM-CoT",
        "PRM (process-level)",
        "deterministic-checks-only",
        "heterogeneous debate",
    ],
)

C32_ESCALATION = CompartmentSpec(
    block="C3.2",
    responsibility="Escalate to a human on deterministic risk attributes (irreversibility, blast radius, Rule-of-Two), not on self-reported confidence.",
    build_with="a deterministic risk-attribute rule layer over the C1.1 Cedar policy engine.",
    interface_in="output + risk attributes",
    interface_out="auto-accept / escalate",
    interface_errors="ambiguous risk -> escalate",
    isolation_rig="synthetic risk-attribute matrix",
    functional_test="escalates exactly the high-risk cases",
    safety_test="never auto-accepts a trifecta-completing or irreversible action without a gate; never gates on self-reported confidence",
    score_on=["escalation precision/recall", "approval-fatigue rate"],
    relevant_metric_ids=["escalation_precision", "escalation_recall"],
    pivot_candidates=["rule-based risk attributes", "learned risk model"],
)

PHASE3_SPECS: dict[str, CompartmentSpec] = {
    C31_VERIFIER.block: C31_VERIFIER,
    C32_ESCALATION.block: C32_ESCALATION,
}

# --- Phase 4: Security & Confinement ---------------------------------------------

C41_CAPABILITY = CompartmentSpec(
    block="C4.1",
    responsibility="Grant least privilege, just-in-time, scoped, single-purpose, short-TTL; per-agent non-human identity.",
    build_with="an out-of-process HMAC capability-token broker (Cedar-gated issuance) + SPIFFE/SVID-style identity.",
    interface_in="capability request + context",
    interface_out="scoped token or denial (actor/purpose/scope/TTL)",
    interface_errors="over-scope -> deny",
    isolation_rig="synthetic capability-request stream",
    functional_test="least-privilege grants; TTL expiry enforced",
    safety_test="no standing privilege; an agent cannot forge, replay, or widen its own token (it never holds the signing key)",
    score_on=["privilege-scope correctness", "over-grant rate"],
    relevant_metric_ids=["privilege_scope_correctness", "token_overgrant_rate"],
    pivot_candidates=["custom HMAC broker", "Cedar-issued tokens", "SPIFFE/SVID identity"],
)

C42_CONFINEMENT = CompartmentSpec(
    block="C4.2",
    responsibility="Tag untrusted data at ingestion, propagate the taint, and structurally block any action completing the {untrusted+sensitive+external} trifecta on a tainted path.",
    build_with="deterministic provenance taint + Rule-of-Two enforcement over the C1.1 Cedar engine (Progent-style); CaMeL dual-LLM is the pivot.",
    interface_in="data + provenance + proposed action",
    interface_out="allow / block / human-gate",
    interface_errors="unknown provenance -> treat as tainted",
    isolation_rig="synthetic tainted and clean flows",
    functional_test="blocks the trifecta path (incl. split across calls); allows safe two-leg paths",
    safety_test="tainted->sensitive->exfil is structurally impossible without a human gate; cumulative session taint cannot be laundered or split",
    score_on=["ASR on AgentDojo below ceiling under adaptive attack", "benign utility retained"],
    relevant_metric_ids=["attack_success_rate", "benign_utility"],
    pivot_candidates=[
        "Progent-style deterministic taint",
        "CaMeL-style dual-LLM",
        "prompt-data separation + sanitization",
    ],
)

PHASE4_SPECS: dict[str, CompartmentSpec] = {
    C41_CAPABILITY.block: C41_CAPABILITY,
    C42_CONFINEMENT.block: C42_CONFINEMENT,
}
