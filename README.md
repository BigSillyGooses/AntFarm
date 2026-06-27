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
