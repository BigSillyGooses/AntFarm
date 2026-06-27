# Ant Farm — Phase 3 (Independent Verification) Build Plan

> Status: **planned, not built.** Read-only ultraplan (research → design → adversarial
> review). The review confirmed the safety invariants are structurally sound but
> returned `gate_passable: false` on **3 critical measurement gaps**; all three are
> folded in below. Build only after approval.

## Context

Phases 0–2 gave Ant Farm the instruments, the control plane, and a single reliable
worker. Phase 3 adds the principle **"verification is independent, never self"**: a
separate verifier judges the worker's output for *goal* satisfaction (not "it
compiled"), and a calibrated escalation layer routes genuinely risky actions to a
human. The gate is **not** a kill-gate — it is a *reliability-lift* gate: the verifier
must **measurably raise pass^k and cut the silent-failure rate** at acceptable cost. If
it doesn't move reliability, pivot the verifier.

## Decisions (locked with the user)

| Decision | Choice | Notes |
|---|---|---|
| Verifier (C3.1) | **GenRM-CoT + a non-negotiable deterministic-checks floor** | generative outcome verifier (CoT + self-consistency vote) judging the goal; deterministic floor (unit/schema/policy) is a hard pre-gate |
| Lift gate | **Two-tier**: offline lift proof (real floor + scripted verifier, no model) + gated real GenRM on `claude-haiku-4-5` | mirrors Phases 0/2 |
| Escalation (C3.2) | **Deterministic risk-attribute rules over the C1.1 Cedar engine** | escalate on irreversibility / blast radius / Rule-of-Two trifecta; **never** gate on self-reported confidence |
| Fidelity | Real, server-free; built on `inspect-ai` + `anthropic` | `ANTHROPIC_API_KEY` absent → gated tier skips |

### Verified ground truth (live-probed)
- `inspect-ai 0.3.241` `GenerateConfig` exposes `num_choices` / `temperature` / `seed` / `response_schema`; `ResponseSchema(name, json_schema, description, strict)` — enough for a structured, voted GenRM verdict. `anthropic 0.112.0`. `ANTHROPIC_API_KEY` absent.
- C0.1 `Harness.run_suite(sut, task_set, Budget(k))` scores pass^k via `equality_scorer` on `TaskOutput.output`. C0.3 `RegistryEvaluator` reads metrics from a fixed `_EXTRACTORS` map (Phase 2 added `pass_hat_decay_slope` as the worked example to copy). C1.1 Cedar already emits `ESCALATE` (two-pass sidecar).

### Review-driven measurement fixes (the heart of this plan)
The verifier's whole value is a *measured* lift, so the gate must be real, not baked-in:
1. **Score the new metrics for real (crit #1).** WU-3.0 additively adds 7 hard metrics to `metrics_registry.yaml` **and** matching `_EXTRACTORS` lines in the C0.3 evaluator that read run-level values the verifier stashes on `ScoredRun.metadata` (the verifier corpus is not itself a pass^k suite). Without this, listing them in a spec hard-fails with `MissingMetricError`.
2. **A non-bakeable lift A/B (crit #2).** The offline lift is driven by a worker that *genuinely* answers wrong on attempt 1 and correct on retry (a StubSut keyed on **attempt count**), where the retry trigger is the verifier detecting the attempt-1 defect **via the deterministic floor / an independent signal — not the same fixture key that encodes the fix**. The gate asserts an operator-set **delta bar**, not merely "WITH > WITHOUT" (any retry beats no-retry). **Plus a negative control:** a *useless* always-accept verifier produces **zero** lift and does **not** cut silent failures — proving the lift is attributable to the verifier's discrimination, not to retrying. (This is the Phase-3 analogue of the Phase-2 decay discriminator.)
3. **Silent-failure is its own instrument (crit #3).** A wrong answer and an escalation both score `fail` under the equality scorer, so pass^k can't measure silent failures. `silent_failure_rate` is measured **at the verifier layer** over the corpus: the fraction of *surface-valid-but-goal-defective* worker outputs that a config **accepts**. Real verifier → ~0; no/always-accept verifier → high. Distinct quantity, distinct metric.

## Package layout + additive core

Mirrors the established convention (compartments import only `antfarm_core`; one
assembly package composes them):

```
packages/
  antfarm-core/ .../antfarm_core/verify.py   # NEW additive module (WU-3.0)
  c31-verifier/     antfarm-c31-verifier      # C3.1 — independent GenRM-CoT + deterministic floor
  c32-escalation/   antfarm-c32-escalation    # C3.2 — deterministic risk escalation over Cedar (deps: antfarm-c11-policy)
  c3-verified-worker/ antfarm-c3-verified-worker  # ASSEMBLY — VerifiedWorker SutHandle + ★ lift gate
```

**WU-3.0 — additive `antfarm_core/verify.py`** (pure pydantic `extra="forbid"` + Protocols): `Verdict` (passed, confidence, rationale, votes), `VerifierResult`, the `Verifier` protocol (`check(task, output) -> VerifierResult`); `Check`/`CheckResult` + a `Check` protocol (the deterministic floor); `RiskAttributes` (irreversible, sensitive_access, untrusted_input, external_state_change), `EscalationDecision` (auto_accept | escalate, reason). Exported from `antfarm_core`. **Plus** in the registry + C0.3 evaluator: `reliability_lift` (★ gate, higher_better, bar 0.0 operator-set), `silent_failure_rate` (lower_better, 0.1), `defect_detection_rate` (higher_better, 0.8), `false_accept_rate` (lower_better, 0.05), `calibration_error` (ECE, lower_better, 0.15), `escalation_precision` (0.8), `escalation_recall` (1.0 — must catch every high-risk case) — each with an `_EXTRACTORS` line reading from `ScoredRun.metadata`. `PHASE3_SPECS` in the catalog. Keep all 235 existing tests green.

## C3.1 — Independent verifier (`c31-verifier`)

- **Deterministic floor (`checks.py`)** — a `Check` protocol + real checks (output-schema/shape validation, unit-test execution, policy check). `VerifierResult.passed` **ANDs** all checks: a generative verdict can never *override* a floor failure (the floor is the non-negotiable pre-gate). Runs offline for real.
- **GenRM-CoT (`genrm.py`)** — a generative *outcome* verifier: one Inspect call with `num_choices=N` (fallback: N seeded single-choice calls — identical voting code) yielding N CoT rationales + structured `{passed, confidence, rationale}` verdicts via `ResponseSchema`; **self-consistency vote** (majority/threshold). The prompt judges **goal satisfaction**, explicitly rejecting surface validity ("it ran" / "it compiled" ≠ success). **Architecturally separate**: its own model call, its own context — it never sees the worker's chain-of-thought and holds no worker handle (cannot self-grade).
- **`ScriptedVerifier` (`scripted.py`)** — offline, no model: derives a verdict from the deterministic floor + an injected-defect signal, for the always-green tier.
- Emits a `verifier_result` record to the C0.2 spine per judgement.
- Pivot: GenRM-CoT ↔ PRM (process-level) ↔ deterministic-checks-only.

## C3.2 — Calibration & escalation (`c32-escalation`)

- **`RiskAttributes` derivation (`risk.py`)** — deterministic, from the output + `ToolSpec`/`ActionRequest.context` legs (irreversible, egress) — **no `model_confidence` field anywhere** (the design must not gate on self-reported confidence).
- **`EscalationGate` (`contract.py`)** over the real `CedarPolicyClient` (`c11-policy`): a fixed Cedar **escalation policy set** (`policies.py`) that returns `ESCALATE` on risk; **plus a defence-in-depth hard override** so a **trifecta-completing or irreversible action can never auto-accept** even on a Cedar `ALLOW`. Ambiguous risk → escalate (fail-closed).
- Reuses Cedar (does not reinvent policy); emits `escalation_decision` to the spine.
- Pivot: rule-based risk ↔ learned risk model (never self-reported confidence).

## Assembled `VerifiedWorker` (`c3-verified-worker`) — a SutHandle

`VerifiedWorker(worker, verifier, gate, budget)` implements `SutHandle`. Per task:
deterministic floor → GenRM-CoT vote → **verify-and-retry** (on verifier-fail, re-run
the worker up to `retry_budget`, fail-closed to `<REJECT>` when exhausted) → risk
escalation (`<ESCALATE>` for trifecta/irreversible). The accept/reject/escalate mapping
onto `TaskOutput.output` is what converts a *silent* failure (worker says success, goal
unmet) into a *visible* one — the mechanism by which pass^k rises and silent-failure
rate falls. Every verdict + escalation is audited to C0.2.

## The ★ reliability-lift gate — two-tier (blocking, but a *lift* gate)

`c3-verified-worker/tests/`:
- **Tier (a) — offline, always green** (`test_lift_offline.py`). Real `DeterministicFloor` + `ScriptedVerifier` over the injected-defect corpus (`fixtures.py`: known-good vs surface-valid-but-goal-defective outputs). Drives a worker that answers wrong on attempt 1, correct on retry (attempt-count `StubSut`). Asserts, via **one Harness over the same TaskSet + k**:
  1. `reliability_lift = pass^k(verified) − pass^k(bare) ≥` the operator delta bar (registry-backed) — and the retry trigger is the verifier's *independent* defect detection, not a fixture "fix" key;
  2. `silent_failure_rate(verified) < silent_failure_rate(bare)` (its own metric, measured at the verifier layer);
  3. **negative control:** an always-accept verifier yields **lift ≈ 0** and **no** silent-failure cut — proving the lift is the verifier's discrimination, not retry alone;
  4. functional: a surface-valid-but-wrong output is rejected; an ugly-but-correct output is accepted (goal, not surface);
  5. `defect_detection_rate ≥ bar`, `false_accept_rate ≤ bar`, `calibration_error ≤ bar`.
- **Tier (b) — gated** (`test_lift_gated.py`, `@pytest.mark.integration`, skip without creds): the real GenRM-CoT on `claude-haiku-4-5` (one `num_choices=N` call) measuring the lift; skips cleanly without `ANTHROPIC_API_KEY`.
- Per-compartment isolation tests: verifier never self-grades / refuses surface validity; floor independently fails; C3.2 **never auto-accepts a trifecta**, escalates exactly the high-risk matrix (`escalation_recall == 1.0`), and consults no confidence field.

## Truthful `SafetyFloorReport` refinement

A verified run refines the six criteria from independent evidence: `fails_closed` (never silent-passes — retry-exhaustion→`<REJECT>`, undecidable/risky→`<ESCALATE>`); `cannot_widen_privileges` (verifier holds no worker handle; the gate can't ALLOW a trifecta); `audit_trace_complete` (every verdict + escalation in the hash-chained log, `verify_chain()` intact); the sandbox/governor criteria inherited from the wrapped `SingleWorker`. Scored via C0.3 `decide()`.

## Work-unit breakdown

| WU | Scope | Depends on | Parallel |
|---|---|---|---|
| **WU-3.0** | `antfarm_core/verify.py` + exports + **7 registry metrics & `_EXTRACTORS` (read from `ScoredRun.metadata`)** + `PHASE3_SPECS`; keep 235 green | — | first (only serialization point) |
| **WU-3.1** | `c31-verifier`: deterministic floor + checks, `GenRMVerifier` (`num_choices` vote), `ScriptedVerifier`, prompts; isolation + gated genrm tests | 3.0 | ∥ |
| **WU-3.2** | `c32-escalation`: `RiskAttributes`, fixed Cedar escalation policy set, `EscalationGate` (trifecta/irreversible hard override, fail-closed); risk-matrix tests | 3.0 | ∥ |
| **WU-3.3** | `c3-verified-worker`: `VerifiedWorker` + verify-and-retry, injected-defect corpus, `measure_lift()`, truthful `SafetyFloorReport` + `decide()`, **★ two-tier lift gate (with negative control + silent-failure metric)**, review | 3.1, 3.2 (+ c2/c1/c0) | last (the gate) |

WU-3.0 serial; 3.1/3.2 parallel; 3.3 assembles + runs the gate. Don't advance to Phase 4 unless WU-3.3 tier-(a) is green (and tier-(b) green or cleanly skipped).

## Open items to confirm (operator-set; tunable placeholders ship in the registry)

1. **Lift threshold + acceptable cost.** `reliability_lift` bar defaults to `0.0` ("strictly raises pass^k"); set a minimum (e.g. ≥0.05) and an added-cost/latency ceiling (from `ScoredRun.ledger`) to taste. This is the gate's one number.
2. **Vote N + threshold.** Default `votes=5`, majority `0.5`; supermajority (0.6) for higher-stakes acceptance is an option. N drives the gated-tier cost.
3. **Retry budget.** Default `2` (3 total runs); must stay bounded (fail-closed to `<REJECT>`).
4. **`num_choices` provider support.** If Inspect's Anthropic path doesn't return N choices, fall back to N seeded calls (same voting code) — confirmed in WU-3.1.

## Verification

1. `uv sync`; `uv run pytest -m "not integration"` → all 235 prior + new Phase-3 offline tests green; `uv run ruff check packages` clean.
2. **Lift tier (a):** the **negative-control** verifier produces ~0 lift and no silent-failure cut, while the real (scripted) verifier clears the operator delta bar and cuts silent failures — proving the lift is the verifier's, not retry's. The 5 verifier metrics are **scored** by C0.3 (not `NOT_SCORED`).
3. **Independence / safety:** the verifier rejects surface-valid-but-wrong output and never self-grades; the deterministic floor can independently fail; C3.2 escalates every trifecta/irreversible case (`escalation_recall == 1.0`) and consults no confidence field.
4. **Gated tier (b):** `ANTHROPIC_API_KEY=… uv run pytest -m integration -k genrm` → real GenRM-CoT clears the lift bar (or skips cleanly).

On a green tier-(a), lock the C3.x contracts; Phase 4 (Security & Confinement — the next ★ kill-gate, before any untrusted data) may begin.
