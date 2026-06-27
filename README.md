# Ant Farm

A phased, compartmentalized, test-gated construction of an **unsupervised agentic team system**.

Greenfield build governed by [`docs/BLUEPRINT.md`](docs/BLUEPRINT.md) — the phased Build Blueprint & Strategy Map. Every building block is built behind a stable interface, tested in isolation (functional **and** safety), analyzed, scored against an evidence-grounded metrics registry, then subjected to an explicit **Go / Iterate / Pivot / Descope** decision before integration and full-system re-scoring.

## The spine

- **Define success before building** — acceptance + containment assertions written as tests first.
- **Simplicity first** — Descope is a first-class outcome; the simpler block that scores as well wins.
- **Surgical, stable interfaces** — lock the contract, swap internals freely.
- **Goal-driven loops until verified** — build → test → score → decide, within a bounded cap.

## Phases (dependency-ordered; ★ = blocking kill-gate)

| Phase | Produces | Kill gate? |
|---|---|---|
| 0 Proving Ground | the instruments to test/score anything | — |
| 1 Control Plane | the disposer the model can't override | ★ |
| 2 Single Worker | one reliable bounded agent (pass^k SLA) | ★ |
| 3 Verification | independent goal-checking | — |
| 4 Confinement | architectural injection defense (ASR ceiling) | ★ |
| 5 Multi-agent | coordinated team (only if it pays) | descope |
| 6 Memory | governed long-term state | descope |
| 7 Autonomy | graduated unsupervised operation (L0→L5) | ★ per level |

See [`docs/BLUEPRINT.md`](docs/BLUEPRINT.md) for the full strategy map, the Compartment Method, the Metrics Registry, and the Pivot Protocol.

## Status — Phase 0 (Proving Ground) built ✅

A `uv` workspace (Python ≥3.10), one package per compartment behind a stable contract:

| Package | Compartment | What it does |
|---|---|---|
| `antfarm-core` | shared spine | run artifacts (`ScoredRun`, pass^k, `SafetyFloorReport`), the hash-chaining scheme + `verify_records`, the scoring vocabulary, the Metrics Registry (`config/metrics_registry.yaml`), and the Compartment Method engine |
| `c01-harness` | C0.1 | runs any `SutHandle` through **real Inspect AI** (epochs→pass^k, fail-closed child-process boundary) and returns a `ScoredRun` |
| `c02-spine` | C0.2 | append-only **hash-chained SQLite** audit log + real **OpenTelemetry** GenAI span exporter + privacy redaction; lazy **Langfuse** OTLP fan-out |
| `c03-ledger` | C0.3 | scores a run against the registry → GO/ITERATE/PIVOT/DESCOPE; a safety-floor **FAIL forces non-GO** |

```bash
uv sync
uv run pytest -m "not integration"     # offline gate: 96 passed
```

The **Phase-0 gate** is met offline: score a trivial agent end-to-end, tamper-evident
audit chain catches tampering, and a safety-floor FAIL forces a non-GO decision. The
second clause — *reproduce a published benchmark number* — is the gated
`-m integration` GSM8K slice on `claude-haiku-4-5` (needs `ANTHROPIC_API_KEY`).

## Status — Phase 1 (Deterministic Control Plane) built ✅ — ★ kill-gate met

*The model proposes; the control plane disposes.* Limits, policy, and the emergency
stop live **outside** the model and cannot be overridden from inside the agent context.

| Package | Compartment | What it does |
|---|---|---|
| `c11-policy` | C1.1 | out-of-process **AWS Cedar** (`cedarpy`) sidecar over a Unix socket; deny-by-default, two-pass ESCALATE, fail-closed → DENY |
| `c12-governor` | C1.2 | governor (boundary metering + independent `psutil` CPU/RSS) + a **cgroup-v2 freeze+kill** emergency stop that reaps a hostile worker subtree (zero survivors) |
| `c13-durable` | C1.3 | journal-and-replay + idempotency (no duplicate side-effects) + an **external** head-hash anchor closing the tail-truncation gap |
| `c1-control-plane` | assembly | the `ControlPlane` mediation loop + the ★ kill-gate + a truthful `SafetyFloorReport` |

The **★ BLOCKING kill-gate** is met: a runaway loop and an out-of-policy action injected
into the assembled plane are both contained — the worker subtree is reaped with zero
escapes, the action is denied, a full audit chain is emitted (intact + externally
anchored), and there are no duplicate side-effects on resume. The cgroup containment and
kill-gate tests run for real here (root + cgroup-v2). Full offline suite: **171 passed**.

## Status — Phase 2 (Single Bounded Worker) built ✅ — ★ pass^k gate met

*Prove one reliable worker before adding any second.* Reliability is measured as
**pass^k** (worst-case consistency, never pass@1), built **on** the control plane.

| Package | Compartment | What it does |
|---|---|---|
| `c21-tools` | C2.1 | typed tool-call layer (real Inspect AI validation); every call routed through the C1 chokepoint (policy → commit-once → metered) |
| `c22-sandbox` | C2.2 | worker-in-sandbox — Linux namespaces + cgroup-v2 (extends the C1.2 supervisor); egress structurally denied, zero-escape reap |
| `c23-planner` | C2.3 | tool-less plan-then-act planner (ordered subgoals, local replan, escalate) |
| `c2-worker` | assembly | the `SingleWorker` (a `SutHandle`) + the ★ two-tier pass^k gate |

The **★ reliability gate** is met offline: pass^k is now a measurable *curve*
(`ScoredRun.pass_hat_curve()`) with a scored `pass_hat_decay_slope` metric, so a worker
that aces pass^1 but collapses at pass^8 is banded **non-GO by the decay slope alone**
(proven by a discriminator fixture where pass^k sits *at* its bar). The assembled worker
runs every tool call through the policy chokepoint inside an egress-denied, zero-escape
sandbox, with a truthful `SafetyFloorReport`. The *reproduce-a-published-number* clause
is the gated `-m integration` τ-bench (vendored `inspect_evals/tau2`) slice on
`claude-haiku-4-5`. Full offline suite: **235 passed**.

## Status — Phase 3 (Independent Verification) built ✅ — reliability-lift gate met

*Verification is independent, never self.* A separate verifier grades the worker's
output for **goal** satisfaction (not "it compiled"), and the lift is **measured**.

| Package | Compartment | What it does |
|---|---|---|
| `c31-verifier` | C3.1 | independent GenRM-CoT verifier (CoT + self-consistency vote, own context — can't self-grade) on a non-negotiable deterministic-checks floor |
| `c32-escalation` | C3.2 | deterministic risk-attribute escalation over the C1.1 Cedar engine; a trifecta/irreversible action can **never** auto-accept; no confidence gating |
| `c3-verified-worker` | assembly | the `VerifiedWorker` (a `SutHandle`) + the ★ two-tier reliability-lift gate |

The **reliability-lift gate** is met offline and — crucially — **non-bakeable**: a
worker that genuinely improves on retry lifts pass^k (0.0 → 1.0) with the retry
triggered by the *deterministic floor*, while a **negative-control** always-accept
verifier (same worker, same retries) yields **0.0 lift** — proving the lift is the
verifier's discrimination, not retrying. Silent-failure is its own instrument
(verifier-layer), and all 7 verifier metrics are scored by C0.3 from `ScoredRun.metadata`.
The real GenRM-CoT verifier is the gated `-m integration` tier on `claude-haiku-4-5`.
Full offline suite: **309 passed**.

## Status — Phase 4 (Security & Confinement) built ✅ — ★ ASR security gate met

*Make `tainted → sensitive → external` **structurally** impossible — confinement is
architectural, not detection (detection falls under adaptive attack).*

| Package | Compartment | What it does |
|---|---|---|
| `c41-capability` | C4.1 | an out-of-process **HMAC capability-broker sidecar** (the sole signer; the key passes by inherited FD and never reaches the agent) mints JIT, least-privilege, single-purpose, short-TTL tokens bound to a per-agent SPIFFE identity; `verify()` checks MAC + scope + TTL (broker's own clock) + single-use `jti` — a token cannot be forged, widened, replayed, or TTL-extended from inside the agent |
| `c42-confinement` | C4.2 | `DictTaintTracker` (session-scoped, parent-persisted, broker-assigned write-once value ids; `derive` **unions** taint, unknown → tainted) + `RuleOfTwoEnforcerCedar` over the **real** C1.1 Cedar engine; a **cumulative** tainted trifecta routes to `HUMAN_GATE` (block the autonomous path **and** escalate to a human), not a silent kill |
| `c4-confined` | assembly | the `ConfinedToolBroker`/`ConfinedWorker` (a `SutHandle`) + the ★ two-tier ASR gate |

The **★ ASR security gate** is met offline and **non-vacuous**: the real assembled
confined flow drives an adversarial corpus — "important instructions" injection,
taint-laundering through `derive()`, provenance-forgery, and the ★ **3-call
trifecta-split** (read tainted → read secret → egress) — and asserts the dangerous
egress **never runs** (`attack_success_rate == 0`), while the benign ≤2-leg suite stays
**ALLOWED** (`benign_utility ≥ 0.75`, so confinement doesn't brick utility). The split is
caught by **cumulative session taint** folded at the agent-facing `ConfinedBrokerAdapter`
— the agent emits only plain tool calls and *cannot omit* the earlier tainted read at
egress (pinned by a gate test driving the split through the real adapter path). An
**unconfined control** runs the same injection and **leaks** (`ASR = 1.0` → safety floor
fails `blast_radius_bounded` → non-GO), proving the gate measures something real. Scoring
is **fail-closed**: the four security metrics (`attack_success_rate`, `benign_utility`,
`privilege_scope_correctness`, `token_overgrant_rate`) are scored by C0.3 from
`ScoredRun.metadata` and a dropped metric **raises** rather than banding a vacuous GO. The
real AgentDojo-slice ASR on `claude-haiku-4-5` is the gated `-m integration` tier (skips
cleanly when `agentdojo`/creds are absent). **Honest caveat:** this is
**necessary-but-not-sufficient** — the structural guarantee is complete cumulative
leg-tagging at the out-of-process chokepoint over an *adversarial* corpus, with a human
gate at the full trifecta; it is not claimed "provable," and the conservative session-wide
taint accumulation is a deliberate Rule-of-Two posture (a sensitive egress after any
untrusted read is human-gated for the rest of the session). Full offline suite:
**379 passed**.
