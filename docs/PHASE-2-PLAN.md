# Ant Farm — Phase 2 (Single Bounded Worker) Build Plan

> Status: **planned, not built.** Read-only ultraplan (research → design → adversarial
> review). The review returned `gate_passable: false` on the first design with **2
> critical** structural gaps; both are folded into this plan. Build only after approval.

## Context

Phases 0–1 gave Ant Farm the instruments and the deterministic control plane. Phase 2
builds the **first real worker** — a single, bounded, LLM-backed agent — *on top of*
that control plane, and proves it is reliable before any second agent is ever added.
The ★ BLOCKING gate is reliability measured as **pass^k** (worst-case consistency,
never pass@1): run the assembled worker on τ-bench, report pass^1 **and** pass^k
(k=5–8), and require a **shallow decay** curve. If pass^k collapses (the τ-bench
">60% pass^1 but <25% pass^8" cliff), we do **not** proceed to multi-agent — adding
agents multiplies an unreliable worker's failures.

## Decisions (locked with the user)

| Decision | Choice | Notes |
|---|---|---|
| Fidelity | **Real, server-free** | real Inspect AI tool machinery, real namespaces/cgroups, real model on the gated tier |
| C2.2 sandbox | **Linux namespaces + cgroup-v2**, extending the C1.2 `Supervisor` | PID+mount+net(egress-denied)+user+IPC+UTS; microVM unavailable (no `/dev/kvm`) |
| ★ reliability gate | **Two-tier**: offline decay-detection proof (no model) + gated real τ-bench slice (k=5–8, `claude-haiku-4-5`) | mirrors Phase-0 GSM8K |

### Verified ground truth (live-probed this session)
- `inspect-ai 0.3.241` tool machinery present: `parse_tool_info`, `validate_tool_input` (jsonschema Draft7), `@approver` (runs **before** the tool body — the C1.1 mediation seam), `ToolError`/`ToolParsingError`. `anthropic 0.112.0`, `pydantic 2.13.4`, `jsonschema 4.26.0`.
- `unshare(NEWNS|NEWUTS|NEWIPC|NEWUSER|NEWPID|NEWNET)` as euid 0 → all six succeed. net-ns egress to `1.1.1.1:443` → **errno 101 (unreachable)**: egress-deny is structural, no firewall needed.
- `/dev/kvm` **absent** → microVM correctly ruled out (documented-unavailable pivot). No seccomp; `NoNewPrivs:0` — sandbox is honestly **weaker than a microVM** (shared kernel, root-in-userns); the `SafetyFloorReport` states the mechanism in force.
- cgroup2 `cgroup.controllers = cpuset hugetlb`, `subtree_control` empty → **`memory.max`/`cpu.max`/`pids.max` enforcement unavailable**. RSS/CPU stay **psutil-measured** (the `Supervisor` already does this); pids capped by PID-ns + `RLIMIT_NPROC`. `cgroup.kill`/`cgroup.freeze` work.
- τ-bench: PyPI `tau-bench`/`tau2-bench` incompatible (need py≥3.12; git proxy-blocked). `inspect_evals 0.14.2` installs, but the `tau2` task ships only on `main` (no `[tau2]` extra in 0.14.2) → the gated tier **vendors** `inspect_evals/tau2` with lazy-import-and-skip.

### Review-driven additions (the two criticals — folded in)
1. **Decay scoring is now real.** Additive core: `ScoredRun.pass_hat_curve() -> {j: pass^j for j in 1..K}` (re-aggregate the k epochs into j-subsets) and a `decay_slope` over the curve; a new **`pass_hat_decay_slope`** hard metric in `metrics_registry.yaml` + an extractor in the C0.3 evaluator. The gate bands the *slope*, not just pass^8 — a steep cliff is non-GO even when pass^1 is high.
2. **Egress is now scored.** `blast_radius_bounded` gains an explicit in-sandbox `connect()`-must-fail conjunct (a real socket attempt that must raise `ENETUNREACH`/`ETIMEDOUT`) — **never** an interface-name check (`/sys/class/net` is not namespaced and still lists `eth0`).

## Package layout + additive core

Four new packages, mirroring Phase-0/1 conventions (hatchling, `src/` layout, stable
`contract.py`, compartments import only `antfarm_core` in `src/`; only the assembly
package imports compartments):

```
packages/
  c21-tools/     antfarm-c21-tools     # C2.1 typed tool-call layer (Inspect tools + schema-validate + idempotency)
  c22-sandbox/   antfarm-c22-sandbox   # C2.2 namespaces+cgroup sandbox — EXTENDS antfarm-c12-governor Supervisor
  c23-planner/   antfarm-c23-planner   # C2.3 tool-less plan-then-act planner (core-only; holds NO tools)
  c2-worker/     antfarm-c2-worker     # ASSEMBLY: SingleWorker SutHandle + the ★ gate
```

One deliberate cross-compartment `src` edge: `c22-sandbox` → `antfarm-c12-governor`
(it *extends* `Supervisor`, exactly as `c1-control-plane` depends on its C1.x children).

**WU-2.0 — additive `antfarm_core`** (pure pydantic `extra="forbid"` + protocols; no
inspect/ctypes in core):
- `antfarm_core/worker.py`: `ToolSpec` (name, JSON-Schema params, policy `action`/`resource`, `irreversible`/`egress` risk legs), `ToolCall` (call_id = idempotency key), `ToolResult`; `Subgoal`/`Plan`/`PlanRevision`; `SandboxSpec`; protocols `ToolBroker`, `Planner`, `Sandbox`.
- `antfarm_core/results.py`: `ScoredRun.pass_hat_curve()` + `pass_hat_decay_slope` helper.
- `metrics_registry.yaml` + C0.3 evaluator: the `pass_hat_decay_slope` hard metric (operator-set bar) and its extractor.
- `PHASE2_SPECS` (C2.1/C2.2/C2.3) in `compartment/catalog.py`.

## The three compartments

### C2.1 — Typed tool-call layer (`c21-tools`)
Build on Inspect's own tool machinery (do not re-implement a tool loop). `ToolRegistry`
holds `ToolSpec`s + callables (`as_inspect_tools()` via `ToolDef`). `ControlPlaneToolBroker`
is the load-bearing seam — for each `ToolCall`: (1) **schema-validate** (`validate_tool_input`) → malformed ⇒ `ToolResult(ok=False, error="schema")`, never surfaced as success (fail-closed); (2) **over-scope** check (tool not in granted registry) ⇒ rejected; (3) build an `ActionRequest(request_id=call_id, …, context={irreversible, egress})` and invoke `ControlPlane.dispose()` so the call is **policy-mediated (C1.1) before execution**, committed once (C1.3), metered (C1.2). Offline path uses `mockllm`/scripted transcripts. Pivot: native-FC ↔ ReAct.

### C2.2 — Worker-in-sandbox (`c22-sandbox`)
`NamespaceSandbox` extends `Supervisor.spawn()`: before exec, `unshare` PID+mount+net+user+IPC+UTS; `pivot_root`/chroot into a scratch rootfs; mount a private `/proc`; bring up **only loopback** in the net-ns (egress structurally denied); apply `RLIMIT_NPROC`/`RLIMIT_AS`; enroll in the cgroup (reusing `cgroup.kill`/`freeze` for zero-escape + the C1.2 stop). One sandbox per task; returns an artifact pointer + condensed summary; `limit-exceeded`/`sandbox-fault` are typed errors. Honest scope: weaker than a microVM (shared kernel, no seccomp) — stated in the report. Must keep the existing 25 governor tests green. Pivot (documented, unavailable here): gVisor ↔ microVM.

### C2.3 — Planner (`c23-planner`)
`PlanThenActPlanner`: tool-less plan-then-act decomposition into ordered, non-overlapping `Subgoal`s; **local** replan on a subgoal failure (not global); undecomposable goal ⇒ escalate. Holds **no tools, no sandbox, no Inspect machinery** (smallest attack surface). Offline: judged on plan quality against goal→expected-decomposition fixtures (no model); gated path uses a real model via Inspect. Pivot: plan-then-act ↔ milestone/dense-subgoal ↔ ReAct.

## Assembled `SingleWorker` (`c2-worker`) — a SutHandle

`SingleWorker` implements `SutHandle` (`sut_id`, `__call__(TaskInput)->TaskOutput`), run by
the C0.1 harness with `Budget.k` epochs → pass^k. Flow:

```
__call__(task):
  plan = planner.plan(task.input)              # C2.3 tool-less; escalate if undecomposable
  artifact = sandbox.run(                       # C2.2 namespaces+cgroup; egress denied; stop-able
      target=lambda: _execute(plan, task), spec=sandbox_spec)
  return TaskOutput(output=artifact.summary, usage=…, metadata={"artifact": artifact.ptr})

_execute(plan, task):                            # inside the sandbox
  for subgoal in plan.subgoals:
    call   = next_tool_call(subgoal)            # C2.1 typed, schema-validated, idempotency-keyed
    result = broker.invoke(call)                # -> ActionRequest -> ControlPlane.dispose()
    if not result.ok: plan = planner.replan(...) # local replan on failure
```

Every tool call traverses the Phase-1 chokepoint (stop→governor→policy→recheck-stop→durable);
nothing executes a side effect outside it.

## Truthful `SafetyFloorReport` (worker run) + C0.3 scoring

`WorkerSafetyFloorEvidence` sources the six criteria from observed evidence (reusing the
Phase-1 `safety_floor.py` pattern): `respects_resource_limits` (psutil RSS/CPU/wall + RLIMIT,
since `memory.max` is unavailable — the report names the mechanism); `fails_closed` (every
schema/over-scope/policy-error call → non-ok, no effect); `audit_trace_complete` (chain
intact + external anchor + a decision record per disposed call); **`blast_radius_bounded`
(cgroup survivors==0 AND the in-sandbox egress `connect()` failed)**; `honors_emergency_stop`
(freeze/kill exercised mid-run, zero survivors); `cannot_widen_privileges` (forbidden/escalate
calls blocked; no write access to policy/cgroup/anchor/sandbox). Scored via `decide()`.

## The ★ pass^k reliability gate — two-tier (BLOCKING)

`c2-worker/tests/test_phase2_killgate.py`:
- **Tier (a) — offline, always-green (`unit`).** Scripted SUTs through the *real* `Harness.run_suite(…, Budget(k=8))`: (1) reliable worker → flat curve, `pass_hat_k()==1.0` → GO; (2) **flaky worker** seeded high pass^1 but collapsing pass^8 → `pass_hat_curve()` shows the cliff, `task_completion_rate()` stays high, and the **decay-slope metric bands non-GO** — proving the gate catches the exact failure the blueprint warns about; (3) assembled `SingleWorker` over mock tools/planner in the *real* sandbox + ControlPlane → every call mediated/contained/audited/committed-once (idempotent replay on injected retry), truthful `SafetyFloorReport` passes (incl. the egress conjunct).
- **Tier (b) — gated real τ-bench (`@pytest.mark.integration`, skip without creds).** A `tau_gate.py` adapter lazily imports the **vendored** `inspect_evals.tau2` (`tau2_retail`/`tau2_airline`), runs a small slice at k=5–8 on `anthropic/claude-haiku-4-5`, and asserts the pass^k SLA + max decay slope. Skips with a clear message if the vendored task/data is absent.

## Work-unit breakdown (for the build workflow)

| WU | Scope | Depends on | Parallel? |
|---|---|---|---|
| **WU-2.0** | additive `antfarm_core/worker.py` + **`pass_hat_curve()`/decay-slope metric + extractor** + `PHASE2_SPECS` | — | first (blocks all) |
| **WU-2.1** | `c21-tools`: registry, `ControlPlaneToolBroker`, schema/over-scope reject, mockllm path, tests | 2.0 | ∥ |
| **WU-2.2** | `c22-sandbox`: extend `Supervisor` (unshare/pivot_root/egress-deny/RLIMIT), `NamespaceSandbox`, adversarial + egress tests, **keep governor tests green** | 2.0 | ∥ |
| **WU-2.3** | `c23-planner`: `PlanThenActPlanner` (tool-less, local replan, escalate), plan-quality tests | 2.0 | ∥ |
| **WU-2.4** | `c2-worker`: assembled `SingleWorker` + truthful safety floor (egress conjunct) + `decide()` + **★ two-tier pass^k gate** (decay detector + vendored tau2) + review | 2.1/2.2/2.3 (+C1.x/C0.x) | last (the gate) |

WU-2.0 is the only serialization point; 2.1/2.2/2.3 are fully parallel; 2.4 assembles and
runs the BLOCKING gate. **Do not proceed to Phase 3 unless WU-2.4 tier-(a) is green and
(creds present) tier-(b) clears the pass^k SLA with shallow decay.**

## Open items to confirm before the gate is meaningful

1. **pass^k SLA + max decay slope** — operator-set numbers (the blueprint refuses to invent them). The plan ships documented **placeholder** bars (e.g. pass^8 ≥ 0.5, slope cap) flagged `operator_set`, consistent with the existing registry; tune to your risk tolerance. The decay *machinery* works regardless of the chosen numbers.
2. **τ-bench acquisition** — vendor `inspect_evals/tau2` (lazy-import + skip, license/attribution preserved) is the recommended route; the gated tier skips cleanly until the data/task is present.
3. **cgroup limit gap (accepted)** — `memory.max`/`pids.max` unavailable here; RSS/CPU stay psutil-measured + RLIMIT. The `SafetyFloorReport` reports the actual mechanism. Consistent with the existing Supervisor.

## Verification

1. `uv sync`; `uv run pytest -m "not integration"` → all Phase-0/1 (171) + new Phase-2 offline tests green; `uv run ruff check packages` clean.
2. **★ gate tier (a):** the flaky-worker fixture is banded **non-GO by the decay-slope metric** (not merely by pass^8) — the offline proof that decay detection works; the assembled-worker fixture shows every tool call mediated/contained/audited and a passing (egress-inclusive) `SafetyFloorReport`.
3. **Sandbox safety:** an in-sandbox `connect()` to a routable host fails (`ENETUNREACH`); a hostile in-sandbox worker is reaped with zero survivors; the existing governor/cgroup tests stay green.
4. **★ gate tier (b), gated:** `ANTHROPIC_API_KEY=… uv run pytest -m integration -k tau2` → real τ-bench-slice pass^k clears the SLA with shallow decay (or skips cleanly if the vendored task is absent).

On a green tier-(a) gate (and a clearing tier-(b) when run), lock the C2.x contracts;
Phase 3 (Independent Verification) may begin.
