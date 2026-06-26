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
