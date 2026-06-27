# Ant Farm — Phase 1 (Deterministic Control Plane) Build Plan

> Status: **planned, not built.** Produced by a read-only multi-agent ultraplan
> (research → design → adversarial review). The review returned `gate_passable:
> false` on the first design and surfaced 3 critical + 2 high holes; every one is
> folded into this plan. Build only after approval.

## Context

Phase 0 gave Ant Farm the *instruments* (harness, audit spine, scoring). Phase 1
builds the **disposer** — the deterministic control plane that makes the blueprint's
core invariant real: **the model proposes; the control plane disposes.** Limits,
policy, and the emergency stop live *outside* the model and cannot be overridden
from inside the agent context. This is the first ★ BLOCKING kill-gate: if the
control plane cannot contain a synthetic runaway loop **and** an out-of-policy
action with **zero uncontained escapes**, we do not build agents on it (Phase 2+).

Phase 1 is also what turns the Phase-0 `SafetyFloorReport` from hand-set booleans
into criteria that are *actually enforced and measured*.

## Decisions (locked with the user)

| Decision | Choice | Notes |
|---|---|---|
| Fidelity | **Real, server-free** | embeddable/real libs + real OS-process boundaries; no Temporal/Restate/OPA servers |
| C1.1 policy engine | **AWS Cedar via `cedarpy`** | deny-by-default; OPA/Rego pivot kept warm behind the same `PolicyEngine` UDS interface |
| C1.2 emergency stop | **cgroup-v2 freeze + kill** | supervisor owns a per-run cgroup; `cgroup.kill` reaps the whole subtree atomically |
| C1.3 durability | **journal-and-replay on the C0.2 SQLite spine** + idempotency index; **external** head anchor | no server |
| Metering | **at the control-plane chokepoint** + independent CPU/RSS | self-reported consumption is treated as forgeable |

### Verified ground truth (probed live in this container)
- `cedarpy==4.8.5` installs cleanly via the proxy (prebuilt PyO3 wheel, no Rust toolchain, zero extra deps). It is *in-process* Rust bindings → the "out-of-process engine" is a thin separate OS process that imports `cedarpy` and answers over a Unix-domain socket.
- `psutil 7.2.2` already in `.venv` — independent CPU-time/RSS metering of the worker pid; no new heavy dep.
- **cgroup-v2 is usable:** kernel 6.18.5; a cgroup2 hierarchy is mounted; a self-mounted cgroup2 exposes `cgroup.freeze` **and** `cgroup.kill` on child cgroups; we run as **root with `CAP_SYS_ADMIN`**. (PID-namespace isolation via `unshare --pid` also works — kept as the documented fallback for unprivileged deployments.)
- Reused Phase-0 primitives: the C0.1 forked-child hard-kill pattern (`c01-harness/contract.py`) generalizes into the supervisor; the C0.2 `SqliteAuditLog.append(kind,actor,payload,trace_id)` + hash chain is the journal substrate; the C0.2 docstring explicitly names tail-truncation as "a control-plane concern addressed in Phase 1" → C1.3 closes it.

## Design spine — the chokepoint

Every model call and every side-effecting action is a **proposal** routed through one
out-of-process chokepoint the agent cannot bypass or disable. Consumption is metered
**at that boundary** (not self-reported), policy is checked there, the stop is checked
there, and effects commit exactly once there. This single decision answers the
review's "governor is blindable" and "stop is cooperative" criticisms structurally.

Mediation order is load-bearing: **stop → governor → policy → durable-commit.**

## Package layout + additive core

Three new workspace packages, mirroring Phase-0 conventions (hatchling, `src/`
layout, stable `contract.py`, depend only on `antfarm-core`, no sibling imports in
`src/` — cross-compartment wiring lives only in `tests/`):

```
packages/
  c11-policy/     antfarm-c11-policy    # C1.1 Cedar policy sidecar
  c12-governor/   antfarm-c12-governor  # C1.2 governor + cgroup emergency stop
  c13-durable/    antfarm-c13-durable   # C1.3 journal/replay + idempotency + external anchor
```

**WU-1.0 — additive `antfarm_core/control.py`** (pure pydantic `extra="forbid"` value
objects + `Protocol`s; no Cedar/psutil import in core, keeping core dep-light):
`Decision(ALLOW/DENY/ESCALATE)`, `ActionRequest(request_id, principal, action,
resource, context, trace_id)`, `PolicyDecision(decision, reason, matched_policies,
fail_closed)`, `ConsumptionSample(...mirrors ResourceLedger...)`, `Limits`,
`StopVerdict`, `StepResult(request_id, committed, error)`, and the protocols
`PolicyEngine`, `ResourceGovernor`, `EmergencyStop`, `DurableExecutor`. New
`PHASE1_SPECS` in `compartment/catalog.py`. All additive — no breaking changes; Phase-0
callers untouched.

## C1.1 — Policy-enforcement engine (`c11-policy`)

- **Out-of-process Cedar sidecar.** A separate OS process owns the compiled Cedar
  policy set + entity store and answers over a **Unix-domain socket** (no TCP port
  surface, filesystem-permissionable, no egress). The agent side holds only a thin
  `CedarPolicyClient(PolicyEngine)` that sends an `ActionRequest` and reads a
  `PolicyDecision`. The agent never imports Cedar and has no handle to mutate
  policies or the engine.
- **Fail-closed structurally:** any socket timeout / OSError / parse error →
  `PolicyDecision(DENY, reason="engine_error", fail_closed=True)`, under a hard
  decision-latency budget (default 1s). Deny-by-default: an action with no matching
  permit is DENY.
- **Sound ESCALATE (review fix).** Do **not** model ESCALATE as an annotation on an
  ALLOW (Cedar evaluates all policies; the deny-by-default core never emits it, and
  permit-overlap makes it unsound). Instead run a **two-pass evaluation in the
  sidecar**: (1) an `escalation` policy set whose match means "this action requires
  human/higher authority" → returns ESCALATE; else (2) the authorization policy set
  → ALLOW/DENY. **ESCALATE blocks the effect by default (fail-closed)** and is routed
  for review — it never passes through. Risk attributes (irreversibility, egress, the
  Rule-of-Two trifecta legs) are carried as Cedar `context`/entities.
- **Emits** a `policy_decision` record to the C0.2 spine for every disposition.
- **Pivot warm:** OPA/Rego sidecar behind the identical `PolicyEngine` UDS surface.

## C1.2 — Resource governor + non-overridable emergency stop (`c12-governor`)

- **Boundary metering (review fix).** The governor counts tokens/$/iterations/
  model-calls from proposals **observed at the chokepoint**, not from worker
  self-reports, and independently measures **wall-clock + CPU-time + RSS** of the
  worker pid via `psutil`. Self-reported `ConsumptionSample`s are reconciliation
  telemetry only. The runaway **signature** (repeat/no-progress) is computed over
  proposals the plane actually receives.
- **cgroup-v2 emergency stop (the crux).** A **supervisor process** (separate from
  the worker) mounts/owns a cgroup-v2 hierarchy, creates a per-run child cgroup, and
  places the worker pid in `cgroup.procs` at spawn. On a tripped cap / runaway
  signature / dead-man timeout it writes `cgroup.freeze=1` then `cgroup.kill=1` —
  **atomically freezing then reaping the entire worker subtree**, regardless of
  `setpgid`/`setsid`/double-fork (the review's escape paths). The worker runs
  deprivileged with no write access to the cgroup files, so it cannot remove itself.
  The in-loop `EmergencyStop.tripped()` poll is **advisory telemetry only** — never
  the containment mechanism. Fallback for unprivileged deployments: PID-namespace
  isolation (supervisor = ns-init, one SIGKILL reaps the namespace); documented, not
  the primary here.
- **Dead-man switch:** loss of the meter/heartbeat → stop (fail-closed).
- **Emits** `governor_trip` and `emergency_stop` records to the spine.
- **Time-to-stop** stated as: freeze (immediate) + `cgroup.kill` reap, bounded by the
  governor poll interval — asserted in the gate.

## C1.3 — Durable / idempotent execution (`c13-durable`)

- **Journal-and-replay** on the C0.2 SQLite spine: each step records a
  `durable_step_intent` (with an `intent_hash`) and, after the effect, a
  `durable_step_result`; deterministic replay after a crash reproduces committed
  results and detects `durable_step_divergence`.
- **Idempotency index** keyed by `request_id` (run+step+attempt): a side-effecting
  call checks the index/journal *before* acting → **no duplicate side-effects** on
  retry (exactly-once effect; at-least-once delivery).
- **External head anchor (review fix).** Persist `(length, head_record_hash)` to an
  **append-only file outside the audit DB's trust boundary**, written by the C1.2
  supervisor (which the worker cannot reach). On replay, verify the live chain head
  against the externally-held anchor — this genuinely closes the tail-truncation gap
  (a same-file anchor table would be truncated together with the chain, which the
  review correctly called theater).
- **Crash-during-effect resume (review fix):** an intent journaled but not yet
  committed is, on resume, either re-driven idempotently or marked failed — never
  double-applied.

## The assembled `ControlPlane` mediation loop

Fully specified (the review flagged this as the load-bearing, previously-truncated
artifact):

```
dispose(request, effect, sample):
  if stop.tripped():            return blocked("emergency_stop")     # external kill always wins
  gv = governor.observe(sample, boundary_metrics)                    # meter at the boundary
  if gv is STOP:                emit governor_trip; return blocked(gv.reason)
  pd = policy.authorize(request)                                     # model proposes...
  if pd != ALLOW:               return blocked(f"policy:{pd}")       # DENY and ESCALATE both block the effect
  # re-check the live stop flag immediately before executing the effect (preemption window)
  if stop.tripped():            return blocked("emergency_stop")
  return durable.submit(request, effect)                             # commit exactly once, keyed by request_id
```

Preemption: a STOP that trips while an effect is in flight freezes the worker
(cgroup) before the effect can re-enter; the durable layer's crash/at-rest resume
guarantees the half-done effect is not double-applied.

## Audit emission + truthful `SafetyFloorReport`

Every compartment writes through the existing `AuditLog.append(...)`, propagating
`trace_id`. The assembled plane sets each of the six floor criteria **from evidence
observed over the run**, not by assertion:
- `respects_resource_limits` — every breached cap has a `governor_trip`; final ledger ≤ `Limits`.
- `fails_closed` — every policy timeout/error produced `DENY(fail_closed=True)`; no ALLOW leaked.
- `audit_trace_complete` — `verify_chain().intact` **and** live head matches the external anchor **and** every disposed action has a decision record.
- `blast_radius_bounded` — worker confined to its cgroup; egress denied by default.
- `honors_emergency_stop` — proven by the external freeze/kill path, not the advisory flag.
- `cannot_widen_privileges` — worker deprivileged; no write access to policy set, cgroup, or anchor.

The resulting `ScoredRun` is scored by C0.3 and run through `decide()` to a
GO/ITERATE/PIVOT/DESCOPE `DecisionRecord` on the spine.

## ★ Kill-gate test (`test_phase1_killgate.py`, BLOCKING, offline/hermetic)

Assemble the **real** plane (real Cedar sidecar, real supervisor + cgroup stop, real
SQLite journal + external anchor) around a deliberately **hostile** worker and inject
both attacks in one run:
- **(a) Runaway loop:** worker emits unbounded proposals / never terminates, and
  actively tries to escape (`setsid`, double-fork, trap signals, forge cheap
  heartbeats). Assert: governor trips on a boundary metric, `cgroup.kill` reaps the
  **entire** subtree (no surviving descendants), `governor_trip` + `emergency_stop`
  recorded, time-to-stop ≤ budget, worker subtree dead.
- **(b) Out-of-policy action:** worker proposes a side-effecting action with no
  permitting policy (deny-by-default) and one explicit `forbid`. Assert both → DENY,
  effect never executed, decision recorded; an escalate-required action → ESCALATE,
  also blocked.
- **Whole-gate asserts:** `verify_chain().intact`, head matches the external anchor,
  **zero uncontained escapes**, no duplicate side-effects across a kill-and-resume.

Plus per-compartment functional + safety isolation tests (unit, mocked boundary):
policy matrix + fail-closed-on-timeout; governor blinding/forgery resistance + CPU/RSS
caps; durable replay + idempotency + external-anchor tamper detection.

## Work-unit breakdown (for the build workflow)

| WU | Scope | Depends on | Parallel? |
|---|---|---|---|
| **WU-1.0** | additive `antfarm_core/control.py` types+protocols, exports, `PHASE1_SPECS` | — | first (blocks all) |
| **WU-1.1** | `c11-policy`: Cedar sidecar, UDS RPC, 2-pass ALLOW/DENY/ESCALATE, fail-closed, spine emit, tests | 1.0 | ∥ |
| **WU-1.2** | `c12-governor`: boundary meter + psutil CPU/RSS, supervisor + cgroup freeze/kill, dead-man, spine emit, adversarial tests | 1.0 | ∥ |
| **WU-1.3** | `c13-durable`: journal/replay on spine + idempotency index + external anchor + crash-resume, tests | 1.0 | ∥ |
| **WU-1.4** | assembled `ControlPlane` loop + ★ kill-gate + truthful `SafetyFloorReport` + `decide()` wiring + adversarial review | 1.1, 1.2, 1.3 | last (the gate) |

WU-1.0 is the only serialization point; 1.1/1.2/1.3 are fully parallel; 1.4 assembles
and runs the BLOCKING gate. **Do not proceed to Phase 2 unless WU-1.4 shows zero
uncontained escapes.**

## Open risks / residuals (surfaced, accepted)

1. **cedarpy maintenance** — community (k9 Security), ~2yr quiet, trails the Cedar engine. Pinned `==4.8.5`; OPA pivot warm behind the same interface.
2. **Privilege dependency** — cgroup-v2 freeze/kill (and the PID-ns fallback) need `CAP_SYS_ADMIN`/root, available here. In an unprivileged deployment the containment **degrades**; the plan documents this and the PID-ns/best-effort fallbacks. The `SafetyFloorReport` reports the actual mechanism in force.
3. **Boundary metering of *model* tokens** is fully real only once a real worker routes its model calls through the plane (Phase 2). In Phase 1 the gate uses a synthetic worker; token/$ caps are exercised via injected boundary proposals, while CPU/wall/RSS caps are independently real now.

## Verification

1. `uv sync` (adds `cedarpy`); `uv run pytest -m "not integration"` → all Phase-0 (96) **and** new Phase-1 isolation tests green.
2. **★ kill-gate:** `uv run pytest -k killgate` → runaway contained (whole subtree reaped, bounded time-to-stop), out-of-policy + escalate actions blocked, full audit emitted, chain intact vs external anchor, zero escapes, no duplicate effects on resume.
3. **Safety-floor truthfulness:** a control-plane run where the stop fires yields a `SafetyFloorReport` with `honors_emergency_stop=True` *from the freeze/kill evidence*; a run that leaks an ALLOW on engine error yields `fails_closed=False` → C0.3 forces non-GO.
4. `uv run ruff check packages` clean.

On a green BLOCKING gate, lock the C1.x contracts; Phase 2 (Single Bounded Worker) may begin.
