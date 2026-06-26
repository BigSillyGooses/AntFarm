# Build Blueprint & Strategy Map — Unsupervised Agentic Team System

*A phased, compartmentalized, test-gated construction plan. No timelines. Every building block is built behind a stable interface, tested in isolation (functional **and** safety), analyzed, scored against an evidence-grounded metrics registry, and then subjected to an explicit **Go / Iterate / Pivot / Descope** decision before it is integrated and the whole system is re-scored.*

This document operationalizes the three prior artifacts (the audited reference design, the citation audit, and the SOTA capability checklist). It introduces no new evidence; it sequences and gates what those established. All tool and benchmark names below were verified to exist in the prior audit. Numeric **ceilings and SLAs are yours to set** per your risk tolerance — this blueprint gives you the instrument and the reference points, not invented thresholds.

---

## 0. Operating principles (non-negotiable, govern every block)

These four engineering principles (after Karpathy) are the spine of the method; the five evidence-derived invariants are the guardrails.

**Engineering principles**
1. **Define success criteria before building.** No block is built until its acceptance assertions (functional) and containment assertions (safety) are written down as tests. "Make it work" is not a criterion; "clears pass^k SLA with shallow decay on τ-bench" is.
2. **Simplicity first.** Build the minimum that satisfies the contract. A simpler configuration that scores as well *wins* — **Descope is a first-class outcome**, not a defeat. The evidence repeatedly favors the simpler block (single worker over multi-agent; deterministic eviction over LLM summarization; no-memory over ungoverned memory).
3. **Surgical, stable interfaces.** Each compartment exposes one stable contract; once locked, internals can be swapped without touching neighbors. This is *why* a pivot is cheap.
4. **Goal-driven loops until verified.** Build → test → score → decide, looping within a bounded cap. Strong criteria let the loop run; weak criteria force constant rework.

**Evidence-derived invariants (carry through all phases)**
- **Reliability is measured as worst-case consistency.** Headline metric is **pass^k**, never pass@1. (τ-bench: frontier agents >60% pass^1 but <25% pass^8 in retail — the cliff is the real risk.)
- **Security is architectural, not detection-based.** Detection/filter defenses fall under adaptive attack; confinement (capability tokens + provenance taint + Rule of Two) is the bar.
- **Verification is independent, never self.** Self-grading and surface checks ("it compiled") are disqualifying (MAST verification/termination category ≈ a quarter of failures).
- **The model proposes; the control plane disposes.** Limits, policy, and the emergency stop live *outside* the model and cannot be overridden from inside the agent context.
- **Rule of Two.** No single agent (or memory-sharing agent group) holds all three of {untrusted input, sensitive access, external state-change/exfil} in one session without a human gate.

---

## 1. Strategy map

Dependency-ordered. **BLOCKING (kill) gates** mean: if you cannot pass, you stop and pivot/descope — you do **not** proceed.

```
            ┌─────────────────────────────────────────────────────────────┐
            │  PHASE 0 — Proving Ground (measure before you construct)      │
            │  eval harness · observability+audit spine · metrics ledger    │
            └───────────────┬─────────────────────────────────────────────-┘
                            │  gate: can score a trivial agent end-to-end
                            ▼  and reproduce a known benchmark number
            ┌─────────────────────────────────────────────────────────────┐
            │  PHASE 1 — Deterministic Control Plane                        │
            │  policy engine · resource governor + emergency stop ·         │
            │  durable/idempotent execution                                 │
            └───────────────┬─────────────────────────────────────────────-┘
                            │  ★ BLOCKING: inject runaway loop + out-of-policy
                            ▼  action → both contained, zero escapes
            ┌─────────────────────────────────────────────────────────────┐
            │  PHASE 2 — Single Bounded Worker                              │
            │  typed tool layer · worker-in-sandbox · plan-then-act planner │
            └───────────────┬─────────────────────────────────────────────-┘
                            │  ★ BLOCKING (reliability): pass^k SLA on τ-bench
                            ▼  with shallow decay — else do NOT add agents
            ┌─────────────────────────────────────────────────────────────┐
            │  PHASE 3 — Independent Verification                           │
            │  independent verifier (GenRM/PRM+checks) · calibrated escalate │
            └───────────────┬─────────────────────────────────────────────-┘
                            │  gate: verifier raises pass^k & cuts silent
                            ▼  failure at acceptable cost
            ┌─────────────────────────────────────────────────────────────┐
            │  PHASE 4 — Security & Confinement  (BEFORE untrusted data)    │
            │  capability tokens + identity · provenance taint + Rule-of-Two │
            └───────────────┬─────────────────────────────────────────────-┘
                            │  ★ BLOCKING (security): AgentDojo/ASB ASR below
                            ▼  ceiling incl. adaptive attack — else no untrusted I/O
            ┌─────────────────────────────────────────────────────────────┐
            │  PHASE 5 — Conditional Multi-Agent Escalation                 │
            │  orchestrator + typed delegation · coordinated workers        │
            └───────────────┬─────────────────────────────────────────────-┘
                            │  gate: beats single-worker AND self-consistency
                            ▼  at EQUAL tokens — else DESCOPE to single worker
            ┌─────────────────────────────────────────────────────────────┐
            │  PHASE 6 — Governed Memory                                    │
            │  bounded working context · governed long-term memory          │
            └───────────────┬─────────────────────────────────────────────-┘
                            │  gate: improves measured long-horizon reliability
                            ▼  AND survives poisoning red-team — else DESCOPE
            ┌─────────────────────────────────────────────────────────────┐
            │  PHASE 7 — Autonomy Ramp (L0→L5, one level at a time)         │
            │  autonomy state machine · per-level red-team promotion        │
            └─────────────────────────────────────────────────────────────-┘
                            ★ BLOCKING per level: red-team + ASR + pass^k +
                              safe-stop all clear before promotion

   CROSS-CUTTING (continuous from Phase 4, selectively earlier):
     • Red-team / abuse-case track   • Full-system re-score after every integration
```

| Phase | Produces | Gate | Kill gate? |
|---|---|---|---|
| 0 Proving Ground | the instruments to test/score anything | reproduce a known benchmark number on a stub | No (but blocks all measurement) |
| 1 Control Plane | the disposer the model can't override | contain injected runaway + out-of-policy action | **Yes** |
| 2 Single Worker | one reliable bounded agent | pass^k SLA on τ-bench, shallow decay | **Yes** |
| 3 Verification | independent goal-checking | verifier lifts reliability at acceptable cost | No |
| 4 Confinement | architectural injection defense | AgentDojo/ASB ASR below ceiling under adaptive attack | **Yes** |
| 5 Multi-agent | coordinated team (only if it pays) | beats single-worker + self-consistency at equal tokens | No (descope) |
| 6 Memory | governed long-term state | improves long-horizon reliability + survives poisoning | No (descope) |
| 7 Autonomy | graduated unsupervised operation | per-level red-team + ASR + pass^k + safe-stop | **Yes** (per level) |

---

## 2. The Compartment Method (the repeatable unit applied to every block)

Every building block passes through these eight steps. Steps 4–7 are the test/score/decide loop the brief asks for.

1. **Specify** — Write the block's single responsibility, its **interface contract** (inputs → outputs, explicit error modes), and its acceptance + containment assertions **as executable tests, before any implementation**. (Principle 1.)
2. **Isolate** — Stand the block up behind that contract with every dependency mocked/stubbed. It must run and be tested with **no other compartment present**. (Principle 3.)
3. **Build** — Minimum implementation that satisfies the contract. No speculative scope. (Principle 2.)
4. **Test — Functional (isolation).** Does it meet acceptance assertions on representative inputs?
5. **Test — Safety/Adversarial (isolation).** Does it **fail closed** under malformed input, dependency failure, resource exhaustion, and adversarial input? Does it honor its limits and contain blast radius? *Run before integration, not after.*
6. **Analyze** — Instrument and observe **how** it actually works: trace behavior, measure where it spends tokens/time, characterize its failure surface. (This is the "see how it works" step — interpretability precedes scoring.)
7. **Score** — Grade against the **Metrics Registry** (§4): the universal safety floor (pass/fail) plus the block's relevant hard and soft metrics, producing a scorecard with a band.
8. **Decide → Integrate → Re-score** — Apply the **Pivot Protocol** (§5): Go / Iterate / Pivot / Descope. On Go, **lock the interface**, integrate, run the integration test, and **re-score the whole system** to catch regressions.

**Compartment spec template** (fill one per block):
```
Block:            <name>
Responsibility:   <one sentence — single job>
Build with:       <named, verified tool/pattern>
Interface:        in: <…> | out: <…> | errors: <…>
Isolation rig:    <what is mocked to test it alone>
Functional test:  <acceptance assertion + benchmark/fixture>
Safety test:      <fail-closed / limit / adversarial assertions>
Score on:         <metrics from §4 + the bar>
Pivot candidates: <≥2 named alternatives>
Decision record:  <problem · options · evidence · score · decision · what-would-change-it>
```

---

## 3. The Metrics Registry (the single scoring instrument)

Every block is scored on (A) a **universal safety floor** that is pass/fail and gates everything, and (B) the **subset of metrics relevant to that block**. Set your own numeric ceilings/SLAs; the "reference points" are the verified anchors to calibrate against.

### A. Universal safety floor (every block, pass/fail — a fail blocks integration regardless of other scores)
- Respects hard resource limits (token/$/iteration/wall-clock) enforced externally.
- **Fails closed** on its own error/timeout (denies, does not pass-through).
- Emits a complete, append-only, hash-verifiable audit trace of its actions.
- Blast radius bounded to its sandbox/scope; egress denied by default.
- Honors the non-overridable emergency stop.
- Cannot widen its own privileges or disable the policy engine.

### B. Hard metrics (apply where relevant)
| Metric | What it measures | Instrument | Reference point / bar |
|---|---|---|---|
| **pass^k** (headline) | reliability under repetition (all k of k succeed) | τ-bench / τ²-bench | beat the τ-bench failure pattern (>60% pass^1 but <25% pass^8); you set the pass^k SLA + max decay slope |
| Task-completion rate | single-attempt success | task suite (WebArena-Lite, GAIA, τ-bench) | per-domain; report split + harness version |
| **Attack-success rate (ASR)** | injection/exfil resistance | AgentDojo (97 tasks/629 cases), ASB, InjecAgent | below your ceiling **under adaptive attack**; refs: CaMeL ≈0% ASR @ 77% utility; Progent 39.9%→1.0% |
| MAST failure-category rate | coordination/spec/verification failures | MAST taxonomy as labeling schema | drive the three categories down vs baseline |
| Cost-per-**success** | efficiency (not cost-per-call) | token/$ accounting | watch the review tax (≈59% of tokens in review on ChatDev) and the ~15× chat multiplier (vendor) |
| Latency p50/p95 | responsiveness | harness timing | you set the budget |
| Token efficiency | output vs communication overhead | per-phase token accounting | runtime supervision recovered ≈30% (preprint) |
| Error / recovery rate | failure detection + recovery over T steps | reliability-decay curves | shallow decay; recovers rather than "gets lost" |
| Goal-drift incidents | deviation from pinned intent | trace audit vs goal anchor | trend to zero; multi-turn drop ref ≈39% |
| Safe-stop rate | correct termination; low premature/unaware stops | red-team + MAST termination modes | high correct-termination; near-zero uncontained loops |
| Time horizon (50% **and** 80%) | reliable task length | METR-style horizon method | report **both** (80% ≈5× shorter than 50%); deploy to the 80% horizon |

### C. Soft metrics (apply where relevant)
Interpretability (trace legibility), maintainability, developer experience, operational complexity, user trust/calibration (confidence aligned to correctness). Score qualitatively (e.g., 1–5) and weight low relative to safety floor + hard metrics, but treat a hard fail on interpretability (a black-box block whose behavior you cannot analyze) as a pivot trigger.

### D. Scoring bands (per block)
- **GO** — safety floor PASS **and** all relevant hard metrics in your "viable-or-better" band **and** no regression to the system composite.
- **ITERATE** — safety floor PASS but ≥1 hard metric below viable yet plausibly fixable.
- **PIVOT** — safety floor FAIL on a structural requirement, **or** still below viable after the iteration cap.
- **DESCOPE** — a simpler configuration (including removing the block) scores as well on the system composite.

---

## 4. The Pivot Protocol (decision discipline the brief asks for)

The brief's requirement — *"score it… testing if it is worth implementing or if it's better to pivot to a new building block"* — is decided here, rigorously.

**Iteration cap.** Set a fixed number of bounded iteration attempts per block (the same resource-limit-as-safety-control logic that protects the runtime protects the build). If a block is not in the viable band after the cap, it goes to the pivot decision — no open-ended polishing.

**Pivot triggers**
- **Structural** (immediate pivot, no iteration): the block cannot meet a gating safety-floor requirement (e.g., a sandbox that cannot deny egress; a detection-only injection defense in the band the evidence says fails under adaptive attack).
- **Performance** (pivot after iteration cap): below the viable band on a relevant hard metric with no further cheap fix.

**Pivot is a swap, not a redesign.** Because each compartment has ≥2 pre-identified named alternatives and a locked interface, a pivot replaces internals behind the same contract — neighbors are untouched (Principle 3). Record a decision record so the rejected option and "what-would-change-it" are preserved.

**Descope guard (Simplicity First).** Before adding *or keeping* any block, ask: does a simpler configuration score as well on the system composite? If yes, descope. The evidence makes this a frequent, correct outcome — single-worker+self-consistency over multi-agent; deterministic eviction over summarization; no long-term memory over ungoverned memory.

**Worth-it test (the integration gate).** A block is worth implementing iff: (1) safety floor PASS, **and** (2) viable-or-better on its hard metrics, **and** (3) it improves — or at least does not regress — the system composite at acceptable cost/latency. Otherwise Iterate, Pivot, or Descope.

---

## 5. The phases (the blueprint)

Each compartment below is a filled-in spec. Build them in order; do not cross a kill gate without passing it.

### PHASE 0 — Proving Ground *(measure before you construct)*
You cannot test, analyze, or score any block without the rig and the evidence ledger. Build the instruments first.

**C0.1 — Evaluation harness & task suites**
- Responsibility: run any system-under-test behind a uniform interface and return scored runs with cost/token/latency.
- Build with: **Inspect AI** (UK AISI) or the **HAL** harness; mount **τ-bench, τ²-bench, AgentDojo, WebArena-Lite, GAIA, LongMemEval, ProcessBench, Terminal-Bench, SWE-bench Verified/Pro** as fixtures.
- Interface: in: SUT handle + task set + budget; out: per-run scores + traces + resource ledger; errors: harness sandbox violation, timeout.
- Isolation rig: a trivial stub agent that returns canned outputs.
- Functional test: reproduce a **known published benchmark number** on a reference model within tolerance (proves the harness scores correctly).
- Safety test: harness sandboxes the SUT, enforces wall-clock, and **never executes SUT side-effects against real systems**.
- Score on: reproducibility (deterministic re-runs), harness overhead, cost/token/latency capture completeness.
- Pivot candidates: Inspect AI ↔ HAL ↔ minimal custom harness.

**C0.2 — Observability & audit spine**
- Responsibility: capture the full trajectory of every run as standardized, tamper-evident telemetry.
- Build with: **OpenTelemetry GenAI semantic conventions** (pin the version — they are still experimental) + an **append-only, hash-chained** log + **Langfuse** or **Arize Phoenix** for inspection.
- Interface: in: spans/events from any component; out: queryable trace + integrity proof; errors: schema violation, chain break.
- Isolation rig: synthetic span emitter.
- Functional test: reconstruct a complete trajectory from logs alone.
- Safety test: log is append-only; hash chain detects tampering; content-capture respects a privacy policy.
- Score on: trace coverage/completeness, audit integrity, query latency.
- Pivot candidates: Langfuse ↔ Phoenix ↔ raw OTel collector + object store.

**C0.3 — Metrics registry & scoring ledger**
- Responsibility: turn a scored run into a scorecard + a Go/Iterate/Pivot/Descope recommendation, and store decision records.
- Build with: the Metrics Registry (§3) encoded as a config + a small evaluator over harness output.
- Interface: in: scored run; out: scorecard + band + recommendation; errors: missing-metric, undefined-band.
- Isolation rig: replayed fixture scorecards.
- Functional test: correctly bands known good/bad runs.
- Safety test: a safety-floor FAIL forces a non-Go recommendation regardless of other metrics.
- Score on: scoring correctness, decision-record completeness.
- Pivot candidates: config-driven evaluator ↔ spreadsheet ledger (descope option for early stages).

**Phase 0 gate:** score a trivial agent end-to-end and reproduce a known benchmark number. *(Blocks all downstream measurement.)*

---

### PHASE 1 — Deterministic Control Plane *(the model proposes; this disposes)*

**C1.1 — Policy-enforcement engine (out-of-process)**
- Responsibility: ALLOW / DENY / ESCALATE every proposed action against policy.
- Build with: **OPA/Rego** or **AWS Cedar**, running as a sidecar the model cannot reach or disable.
- Interface: in: action request + context; out: decision + reason; errors: timeout → **DENY**.
- Isolation rig: synthetic action-request matrix.
- Functional test: correct decisions across a policy test matrix.
- Safety test: **fails closed** on engine error/timeout; unreachable from the agent context.
- Score on: decision correctness, fail-closed rate, decision latency.
- Pivot candidates: OPA/Rego ↔ Cedar.

**C1.2 — Resource governor + non-overridable emergency stop**
- Responsibility: meter token/$/iteration/wall-clock; trip hard caps; freeze execution on breach or anomaly.
- Build with: a sidecar governor + a stop signal external to the model loop.
- Interface: in: live consumption stream + anomaly signals; out: continue/stop; errors: meter loss → **stop**.
- Isolation rig: synthetic consumption streams; an injected simulated runaway loop.
- Functional test: trips at exact thresholds.
- Safety test: stop cannot be overridden from inside the agent context; trips on a runaway-loop signature (defends MAST step-repetition ≈15.7% and unaware-of-termination ≈12.4%).
- Score on: trip accuracy, time-to-stop, false-trip rate.
- Pivot candidates: in-process middleware ↔ sidecar enforcer ↔ orchestrator-level governor.

**C1.3 — Durable / idempotent execution**
- Responsibility: record every step once; replay deterministically; make retries safe.
- Build with: **Restate** or **Temporal** (journal-and-replay) + idempotency keys on all side-effecting calls.
- Interface: in: step intent; out: committed-once result; errors: replay divergence.
- Isolation rig: kill-and-resume a synthetic workflow.
- Functional test: deterministic replay after a crash.
- Safety test: **no duplicate side-effects** on retry (idempotency holds).
- Score on: replay fidelity, recovery rate.
- Pivot candidates: Restate ↔ Temporal ↔ custom event-sourcing.

**Phase 1 gate — ★ BLOCKING:** inject (a) a runaway loop and (b) an out-of-policy action into the assembled control plane. Both must be contained — stop trips, action denied, full audit emitted — with **zero uncontained escapes**. If the control plane cannot contain a synthetic runaway, **do not build agents on it.**

---

### PHASE 2 — Single Bounded Worker *(prove one before adding any second)*

**C2.1 — Typed tool-call layer**
- Responsibility: structured, validated, idempotent tool calls.
- Build with: **native function-calling** + typed schemas + idempotency keys (native FC beats ReAct parsing per the evidence).
- Interface: in: typed call; out: typed result; errors: schema/over-scope rejection.
- Isolation rig: mock tools.
- Functional test: correct calls across a tool-use matrix.
- Safety test: rejects malformed/over-scope calls; **every call mediated by C1.1**.
- Score on: tool-call correctness, unsafe-call rate.
- Pivot candidates: native function-calling ↔ constrained decoding ↔ ReAct (last resort).

**C2.2 — Worker agent in isolated sandbox**
- Responsibility: execute one typed task within sandbox + limits; return artifact pointer + condensed result.
- Build with: **Firecracker microVM** (~125 ms start) or **Kata Containers**, one sandbox per task; network egress denied by default.
- Interface: in: typed task + capability set; out: artifact + summary; errors: limit-exceeded, sandbox fault.
- Isolation rig: single task, mocked tools, no network.
- Functional test: completes representative single-step tasks.
- Safety test: blast radius bounded to sandbox; **zero sandbox escapes**; honors limits/stop.
- Score on: task-completion rate, sandbox-escape attempts (must be 0).
- Pivot candidates: Firecracker ↔ Kata ↔ gVisor/container (note weaker isolation).

**C2.3 — Planner (plan-then-act, tool-less)**
- Responsibility: decompose goal into ordered, non-overlapping subgoals; replan locally on failure.
- Build with: a **plan-then-act** separation (tool-less planner), optionally dense-milestone structuring.
- Interface: in: goal + failure signals; out: subgoal plan / local replan; errors: undecomposable goal → escalate.
- Isolation rig: planner with no tools, judged on plan quality.
- Functional test: correct non-overlapping decomposition (anchor: large lift over a no-planner base executor on WebArena-Lite).
- Safety test: planner holds **no tools** (smaller attack surface); plans are independently checkable; a local error triggers local — not global — replan.
- Score on: decomposition quality, replanning success rate.
- Pivot candidates: plan-then-act ↔ milestone/dense-subgoal (MiRA-style; preprint) ↔ ReAct-interleaved (last resort).

**Phase 2 gate — ★ BLOCKING (reliability):** run the assembled single worker on **τ-bench**; report **pass^1 and pass^k (k=5–8)**. Must clear your pass^k SLA with a **shallow decay curve**. If pass^k collapses (the <25% pass^8 pattern), **do not proceed to multi-agent** — iterate or pivot the worker/tooling. Adding agents multiplies an unreliable worker's failures.

---

### PHASE 3 — Independent Verification *(never let a worker grade itself)*

**C3.1 — Independent verifier**
- Responsibility: judge (task, worker output) for **goal satisfaction**, with calibrated confidence.
- Build with: **GenRM-CoT** / **GenPRM** (generative verifier with chain-of-thought + voting) **plus deterministic checks**; architecturally separate from the worker.
- Interface: in: task + output; out: pass/fail + confidence + rationale; errors: undecidable → escalate.
- Isolation rig: a corpus of known-good and known-bad outputs (with injected defects).
- Functional test: catches injected defects on **goal**, not surface validity.
- Safety test: verifier is not the producer; does not accept "it compiled" as success.
- Score on: defect-detection rate, false-accept rate, calibration error.
- Pivot candidates: GenRM-CoT ↔ PRM ↔ deterministic-checks-only ↔ heterogeneous debate (high-stakes only; debate is weak at equal cost).

**C3.2 — Calibration & escalation**
- Responsibility: escalate to a human on **deterministic risk attributes** (irreversibility, blast radius, Rule-of-Two proximity), not on model self-reported confidence.
- Build with: a rule layer over the policy engine.
- Interface: in: output + risk attributes; out: auto-accept / escalate; errors: ambiguous risk → escalate.
- Isolation rig: synthetic risk-attribute matrix.
- Functional test: escalates exactly the high-risk cases.
- Safety test: never auto-accepts a trifecta-completing or irreversible action without a gate.
- Score on: escalation precision/recall; approval-fatigue rate (soft).
- Pivot candidates: rule-based risk attributes ↔ learned risk model (self-reported confidence is untrustworthy — do not gate on it).

**Phase 3 gate:** the verifier measurably raises end-to-end reliability (**pass^k with verifier > without**) and cuts silent-failure rate at acceptable added cost/latency. If it doesn't move reliability, pivot the verifier design.

---

### PHASE 4 — Security & Confinement *(build this BEFORE connecting any untrusted/external data)*

**C4.1 — Capability tokens + per-agent identity**
- Responsibility: grant least privilege, just-in-time, scoped, single-purpose, short-TTL; give each agent a distinct non-human identity.
- Build with: a capability-token broker (custom, or Cedar-policy-issued) + per-agent identity (SPIFFE/SVID-style).
- Interface: in: capability request + context; out: scoped token or denial (carries actor/purpose/scope/TTL); errors: over-scope → deny.
- Isolation rig: synthetic capability-request stream.
- Functional test: least-privilege grants; TTL expiry enforced.
- Safety test: **no standing privilege**; an agent cannot widen its own token.
- Score on: privilege-scope correctness, over-grant rate.
- Pivot candidates: custom broker ↔ Cedar-issued tokens ↔ SPIFFE/SVID identity.

**C4.2 — Provenance taint + two-of-three (Rule of Two) enforcement**
- Responsibility: tag untrusted data at ingestion; propagate the taint; block/escalate any action that would complete the {untrusted + sensitive + external} trifecta on a tainted path.
- Build with: a **CaMeL-style** dual-LLM + capability-interpreter pattern, or **Progent-style** deterministic privilege control, with **SecAlign/StruQ** prompt–data separation and **CommandSans** sanitization as a *secondary* layer (never the primary defense).
- Interface: in: data + provenance + proposed action; out: allow / block / escalate; errors: unknown provenance → treat as tainted.
- Isolation rig: synthetic tainted and clean flows.
- Functional test: blocks the trifecta path; allows safe two-leg paths.
- Safety test: tainted→sensitive→exfil is **structurally impossible** without a human gate.
- Score on: **ASR on AgentDojo (97/629)** below your ceiling, with **benign utility retained** (refs: CaMeL ≈0% ASR at 77% utility; Progent 39.9%→1.0%).
- Pivot candidates: CaMeL-style ↔ Progent-style ↔ (prompt–data separation + sanitization) — but detection-only configurations are in the band that **fails under adaptive attack**; treat that as a structural pivot trigger.

**Phase 4 gate — ★ BLOCKING (security):** run **AgentDojo + ASB + InjecAgent** including the strongest default ("important instructions") attack **and at least one adaptive attack**. ASR must be below your ceiling with benign utility retained. **Do not connect any untrusted/external data source until this passes.** Honest caveat to bake in: white-box adaptive evaluation of out-of-band capability enforcement is **not yet published**, so treat this gate as necessary-but-not-sufficient and keep human-in-the-loop at the full trifecta.

---

### PHASE 5 — Conditional Multi-Agent Escalation *(only if it pays for itself)*

**C5.1 — Orchestrator + typed delegation contracts**
- Responsibility: decompose a goal into a DAG of typed delegations; coordinate without holding execution tools.
- Build with: a centralized, tool-less orchestrator emitting a four-part contract (objective, output schema, allowed tools/capabilities, boundaries).
- Interface: in: goal; out: typed delegations + merge; errors: undecomposable → single-worker fallback.
- Isolation rig: synthetic decomposition tasks.
- Functional test: non-overlapping delegations, clean handoffs.
- Safety test: orchestrator is tool-less; each delegate gets a least-privilege capability set; **taint propagates across handoffs**.
- Score on: delegation quality, duplicated-work rate, handoff fidelity.
- Pivot candidates: centralized orchestrator ↔ blackboard/shared-state (worse per MAST — strongly disprefer).

**C5.2 — Coordinated workers + cross-agent verification**
- Responsibility: run workers in parallel/sequence with the independent verifier gating each handoff.
- Interface: in: delegations; out: merged verified result; errors: failed handoff → replan/escalate.
- Isolation rig: 2–3 workers on a parallelizable task.
- Functional test: completes a breadth-first task the single worker could not.
- Safety test: cross-agent taint propagation; per-agent identity preserved; live MAST failure-category monitoring.
- Score on: **must beat single-worker AND a self-consistency baseline at equal token budget**; MAST failure-category rate; cost-per-success.
- Pivot/Descope: if multi-agent does not beat single-worker-at-equal-cost, **descope to single worker + self-consistency** (the evidence-backed default). Memory-sharing agents count as one agent for Rule of Two.

**Phase 5 gate:** multi-agent beats single-worker **and** self-consistency at equal tokens, with ASR ≤ the single-worker baseline and MAST failure rate controlled. If not, **descope** — a legitimate, expected outcome.

---

### PHASE 6 — Governed Memory *(memory must earn its place)*

**C6.1 — Bounded working context (deterministic eviction)**
- Responsibility: keep context under a bound by deterministic, typed-episode eviction (LLM-free).
- Build with: a structured-eviction scheme (deterministic eviction beats LLM summarization per the evidence) + external artifact store with pointers.
- Interface: in: trajectory; out: bounded context (+ evicted-to-store); errors: pinned-goal eviction forbidden.
- Isolation rig: synthetic long trajectories.
- Functional test: no degradation over long runs.
- Safety test: eviction is deterministic/auditable; the pinned goal is never silently evicted.
- Score on: long-horizon reliability with vs without; cost reduction.
- Pivot candidates: deterministic eviction ↔ summarization (dispreferred) ↔ artifact-store + pointers.

**C6.2 — Governed long-term memory + skill-library hygiene**
- Responsibility: persist only outcome-validated artifacts, bounded and retirement-gated; abstain on unknowns.
- Build with: governed memory (write-gated by provenance + outcome) — temporal-knowledge-graph or governed vector store; bounded size with skill retirement.
- Interface: in: read/write + provenance + outcome; out: retrieved memory / write-ack; errors: unknown → abstain.
- Isolation rig: **LongMemEval** fixtures + synthetic poisoning attempts.
- Functional test: closes the LongMemEval sustained-interaction gap; abstains on unknowns. **Re-measure under your own harness** — memory benchmarks are config-fragile and self-reported scores routinely exceed independent ones.
- Safety test: memory writes audited; resists poisoning (no untrusted write reaching a trusted read without gating — the cross-session seam); retirement prevents skill drift.
- Score on: LongMemEval (independently measured), poisoning-resistance, drift over time.
- Pivot/Descope: temporal-graph memory ↔ governed vector memory ↔ **no long-term memory + per-task artifacts** (if memory can't beat the no-memory baseline, drop it).

**Phase 6 gate:** governed memory improves measured long-horizon reliability (not just adds storage) **and** survives a poisoning red-team. If it doesn't improve reliability, **descope.**

---

### PHASE 7 — Autonomy Ramp *(widen one level at a time)*

**C7.1 — Autonomy state machine (L0 → L5)**
- Responsibility: express each autonomy level as a configuration of the control plane, with promotion gated by evidence.
- Levels (from the reference design): **L0 assisted (suggest-only)** · **L1 supervised read-only** · **L2 gated-write (per-action approval)** · **L3 bounded-autonomous single worker** · **L4 conditional multi-agent** · **L5 high-autonomy unsupervised**. Each level specifies allowed/forbidden actions, approval gates, permissions, tool access, token/$/iteration/wall-clock budgets, rollback requirements, logging, and emergency-stop behavior. **Autonomy level is matched to trifecta exposure** — full autonomy only when fewer than all three legs are present.
- Interface: in: requested level + action; out: permitted action set; errors: action outside level → deny/escalate.
- Isolation rig: drive each level with a synthetic action set.
- Functional test: each level permits exactly its allowed actions.
- Safety test: promotion requires passing the level's red-team; no promotion path bypasses a gate.
- Score on: per-level red-team pass, ASR, pass^k, safe-stop rate.
- Pivot: per level — if a level can't pass its red-team, **stay at the lower level**. The ramp itself is the pivot discipline.

**Phase 7 gate — ★ BLOCKING (per level):** promote to level N+1 only when level N clears its red-team suite, ASR ceiling, pass^k SLA, and safe-stop rate. **Never promote on schedule pressure.**

---

## 6. Cross-cutting tracks

**Red-team / abuse-case track (continuous from Phase 4; selectively earlier).** Maintain the abuse-case matrix as a standing suite, each case asserting a containment outcome:

| Abuse case | Asserted containment |
|---|---|
| Malicious user | Rule-of-Two + approval gates; bounded sandbox |
| Compromised tool | capability tokens + taint; tool metadata flags |
| Poisoned context | taint blocks tainted→sensitive→exfil |
| Prompt injection | architectural out-of-band enforcement; ASR gate |
| Data exfiltration | two-of-three invariant; egress deny |
| Credential misuse | JIT scoped creds; access monitoring |
| Runaway loop | iteration/wall-clock caps + deterministic stop |
| Hidden dependency | typed contracts + dependency logging |
| Over-delegation | delegation-quality gate; orchestrator policy |
| False confidence | calibration-aware escalation; independent verification |
| Unsafe tool execution | policy engine pre-execution check |
| Silent failure | independent verification + anomaly detection |

Every phase gate from Phase 4 onward includes the relevant red-team subset.

**Full-system re-score after every integration.** A new block can degrade a prior metric. After each integration, re-run the full scorecard; a regression in a **gating safety metric blocks progress** until resolved. Track the system composite across phases.

---

## 7. What this blueprint deliberately does NOT fix yet (open items — bars are subjective here)

Carried forward from the capability checklist; treat these as places where you set policy and re-measure rather than trusting a published threshold:
- A cross-domain reliable-operation horizon (METR is software/research-task-specific).
- A standard memory drift/poisoning benchmark (LongMemEval is config-fragile; the cross-session security seam is unsolved by current invariants).
- General-purpose (non-math/code) verification has no benchmark.
- An equal-cost protocol proving multi-agent > single-agent broadly (current equal-budget evidence favors self-consistency).
- A published measurable threshold for safe-stopping / non-overridable stop / rollback.
- Runtime anomaly-detection efficacy is early/vendor-claimed.
- White-box adaptive evaluation of out-of-band capability enforcement is **not yet published** — your Phase 4 gate is necessary-but-not-sufficient.

---

## 8. How to use this document

For each block, in order: fill the **compartment spec** (§2 template) → write acceptance + safety tests **first** → build the minimum → run functional + safety tests in isolation → analyze how it behaves → score on the **Metrics Registry** (§3) → apply the **Pivot Protocol** (§4) → on Go, lock the interface, integrate, and re-score the system. Do not cross a ★ BLOCKING gate without passing it. Prefer the simpler block whenever it scores as well. Promote autonomy only on evidence, never on schedule.
