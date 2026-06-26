# Clean-Room Blueprint: SME Roster and Agentic Build-Team Architecture for an Unsupervised Agentic Team System

> Companion to [`BLUEPRINT.md`](BLUEPRINT.md). The blueprint defines *what* gets built and *which gates* govern it; this document defines *who must be in the room* (18 SME domains) and *how that roster maps onto an agentic build-team* of primary agents, sub-agents, and human-gated roles under a centralized, tool-less orchestrator.

## 1. Executive Summary

This blueprint answers two coupled questions. First, **who must be in the room** to execute the 8-phase, gate-driven build of an unsupervised agentic-team software system. Second, **how that human expert roster maps onto an agentic build-team** in which subject-matter experts (SMEs) become primary agents that coordinate specialized sub-agents under a centralized, tool-less orchestrator.

We identify **18 SME domains** (the 15 mandated plus three the research shows are genuinely required: identity & access / secrets engineering, MLOps & release engineering, and incident response / on-call). Each is documented with contribution, decisions owned (mapped to the Go/Iterate/Pivot/Descope gates), tasks per phase, and a verified modern toolkit.

The single most important finding: **the security and governance posture of this system is necessary-but-not-sufficient at the model layer, and must be enforced architecturally and kept human-gated on the full-trifecta path.** Every model-layer prompt-injection defense tested adversarially to date falls under adaptive attack — the team behind "The Attacker Moves Second" (Nasr, Carlini, Sitawarin, Schulhoff et al., spanning OpenAI/Anthropic/Google DeepMind/ETH Zürich; arXiv:2510.09023) reports they "bypass 12 recent defenses (based on a diverse set of techniques) with attack success rate above 90% for most; importantly, the majority of defenses originally reported near-zero attack success rates." The build must therefore lean on architectural confinement (the Rule of Two, capability-based control à la CaMeL/Progent, out-of-band policy enforcement, microVM isolation) rather than on model robustness, and the path that completes the lethal trifecta must stay behind a human approval gate.

A second decision-critical finding: **multi-agent escalation is not free and not automatically better.** At equal compute, single agents frequently match multi-agent systems, and multi-agent systems consume far more tokens — Anthropic's engineering team reports that "agents typically use about 4× more tokens than chat interactions, and multi-agent systems use about 15× more tokens than chats" (vendor source). So Phase 5 must be gated on beating a single worker AND self-consistency at equal token budget, not adopted by default.

In the agentic translation, we recommend: evaluation, security/red-team, observability/SRE, planning, memory, durable-execution, and verification SMEs become **primary agents** (their work is high-volume, well-instrumented, and verifiable); governance/safety, security sign-off, IAM/secrets root-of-trust, and incident command remain **human-gated roles** by design under the Rule of Two; and inference-serving, sandbox/platform, data engineering, cost/FinOps, prompt/context, and QA function as **shared services or sub-agents**. All agents receive per-agent non-human identity, least-privilege just-in-time capability tokens, and append-only hash-chained audit, aligned to the NIST AI RMF (AI 100-1) and its Generative AI Profile (AI 600-1).

## 2. Research Methodology & Source-Quality Standard

**Source tiers.** We tiered evidence as follows and label it inline throughout:

- **Tier 1 (strongest): standards bodies and official documentation** — NIST AI RMF (AI 100-1) and the Generative AI Profile (NIST AI 600-1, July 2024); OpenTelemetry GenAI semantic conventions; OWASP Non-Human Identities Top 10; official project docs for Firecracker, Kata Containers, Temporal, Restate, Open Policy Agent, AWS Cedar, Inspect AI.
- **Tier 2: peer-reviewed / reviewed-venue research** — e.g., τ-bench (ICLR 2025); SecAlign (ACM CCS 2025); the ICLR 2025 Blogposts-track critique of multi-agent debate; LongMemEval (ICLR 2025).
- **Tier 3: arXiv preprints (NOT peer-reviewed; flagged as such)** — τ²-bench, CaMeL, Progent, GenPRM, MAST, "AI Agents That Matter," "The Attacker Moves Second," and 2025–2026 benchmarks. These carry **contamination and reproducibility risk** and are treated as provisional.
- **Tier 4 (weakest): vendor blogs and secondary explainers** — used only for industry-practice color and explicitly labeled "vendor."

**Verify-before-trust.** Every named benchmark, framework, standard, and tool below was checked against a primary or official source. Where the field has **not converged on a numeric threshold**, we say so and give the *instrument* plus reference points rather than inventing a number. METR-style measurements are reported at **both 50% and 80%** horizons as the field requires.

**Contamination & reproducibility caveats applied throughout.** Agent benchmarks are dynamic and frequently revised (τ-bench shipped 75+ task fixes after the SABER analysis; AgentDojo is a "dynamic environment" explicitly designed to be extended). Leaderboard numbers age quickly; we cite metrics as *instruments*, not as fixed targets.

## 3. SME Roster

Each SME is documented with **Contribution**, **Decisions owned**, **Tasks performed**, and **Modern toolkit**.

### 3.1 Agentic-System / Multi-Agent Orchestration Engineer

**Contribution.** Owns the central nervous system of the build: the tool-less orchestrator/planner, typed delegation contracts, and the conditional escalation from single worker to coordinated multi-agent (Phases 2, 5). Co-owns durable execution boundaries with the distributed-systems SME.

**Decisions owned.** Single-worker vs. multi-agent topology; the Phase-5 Go/Iterate/Pivot/Descope decision (does multi-agent beat a single worker AND self-consistency at equal token budget?); delegation-contract schemas; orchestrator centralization (tool-less lead coordinating workers).

**Tasks performed.** Phase 2: build plan-then-act tool-less planner and bounded worker loop. Phase 5: implement centralized orchestrator with typed delegation contracts and cross-agent verification; run the equal-budget bake-off. All phases: instrument MAST failure-mode tracking.

**Modern toolkit.** *Orchestrator-worker pattern* (lead agent coordinates parallel subagents) — documented by Anthropic's engineering team ("How we built our multi-agent research system," vendor). **MAST (Multi-Agent System Failure Taxonomy)**, Cemri et al., arXiv:2503.13657 (preprint): 14 failure modes in 3 categories (specification/system-design, inter-agent misalignment, verification/termination), with an LLM-as-judge annotator at ~94% accuracy / Cohen's κ ≈ 0.77–0.88. Critical caution, well-evidenced: **multi-agent does not reliably beat single-agent at equal compute** — "AI Agents That Matter" (Kapoor et al., Princeton, arXiv:2407.01502, preprint) shows simple baselines rival complex architectures and demands cost-controlled evaluation; the ICLR 2025 Blogposts-track multi-agent-debate critique finds MAD "do[es] not consistently outperform … Chain-of-Thought and Self-Consistency." Anthropic's vendor data quantifies the cost: multi-agent systems "use about 15× more tokens than chats," and in their favorable internal research eval a Claude Opus 4 lead with Sonnet 4 subagents "outperformed single-agent Claude Opus 4 by 90.2%" — but token usage alone explained ~80% of performance variance, underscoring that the gain tracks compute, not architecture per se. Typed handoff primitives exist in agent SDKs (OpenAI Agents SDK "handoffs" with Pydantic `input_type` schemas — vendor docs) and cross-agent protocols (Agent2Agent/A2A, Google, April 2025 — open spec).

### 3.2 Agent Security, Threat Modeling & Red-Teaming Engineer

**Contribution.** Owns Phase 4 (Security & Confinement) and the cross-cutting red-team track. Defines and enforces the **Rule of Two** invariant and the security kill-gate (attack-success-rate under adaptive attack).

**Decisions owned.** The Phase-4 security gate (ship/iterate based on ASR under adaptive attack); which capability combinations are permitted (the two-of-three Rule-of-Two decision); whether an action that would complete the lethal trifecta is allowed at all (default: human-gated). Sign-off authority is **human** by design.

**Tasks performed.** Threat-model each building block; build provenance-taint propagation; implement just-in-time scoped capability tokens; run adaptive prompt-injection campaigns each integration; maintain the abuse-case library.

**Modern toolkit.** **Lethal trifecta** (Simon Willison, June 2025): private data + untrusted content + external communication. **Agents Rule of Two** (Meta AI security team, formalized Nov 2025; documented by Willison and security vendors): an unsupervised agent may satisfy at most two of {processes untrusted input, has access to sensitive systems/data, can change state or communicate externally}; if all three are required without a fresh session, the agent must be human-supervised. Benchmarks: **AgentDojo** (Debenedetti et al., NeurIPS 2024; 97 user tasks, 629 security cases, dynamic environment), **InjecAgent**, **Agent Security Bench (ASB)**. Architectural defenses: **CaMeL** (Google DeepMind, arXiv:2503.18813, preprint — dual privileged/quarantined LLM + capabilities; the paper reports solving "77% of tasks with provable security (compared to 84% with an undefended system) in AgentDojo"), **Progent** (arXiv:2504.11703, preprint — programmable least-privilege tool-call control via JSON DSL; a 2026 systematic analysis records that "Progent introduced programmable privilege control reducing attack success from 41.2% to 2.2%"). Prompt-data separation: **SecAlign** (ACM CCS 2025, peer-reviewed) and **StruQ** (fine-tuning defenses). **Decisive caveat (Tier 2/3):** "The Attacker Moves Second" (arXiv:2510.09023, preprint) bypassed 12 recent defenses with >90% ASR for most, despite their near-zero originally-reported rates — therefore **detection/robustness defenses are necessary-but-not-sufficient**, and confinement + the Rule of Two are the load-bearing controls. Sanitization (CommandSans) is an emerging adjunct.

### 3.3 Evaluation & Benchmark Engineer for Agents

**Contribution.** Owns Phase 0 (evaluation harness, task suites, metrics registry, scoring ledger) and the full-system re-score after every integration. Defines the reliability kill-gate (pass^k).

**Decisions owned.** Harness design and contamination controls; which benchmarks gate which phase; the pass^k threshold instrument (the field has **not converged** on a universal k or pass-rate cutoff — we specify the instrument, not an invented number); accept/reject of a build block on functional grounds.

**Tasks performed.** Build reproducible, cost-controlled harness; curate held-out suites; run contamination audits; compute pass^k and report 50%/80% reliability horizons; maintain the scoring ledger.

**Modern toolkit.** **pass^k** reliability metric, introduced with τ-bench (Yao et al., arXiv:2406.12045, ICLR 2025), which found "even state-of-the-art function calling agents (gpt-4o) succeed on <50% of the tasks, and are terribly inconsistent (pass^8 < 25% in retail)" — GPT-4o on τ-retail falls from pass^1 ≈ 61.2% to pass^8 ≈ 25%, a concrete illustration of why single-shot accuracy is misleading for unsupervised operation. Benchmarks (verify currency; all dynamic): **τ-bench / τ²-bench** (Sierra Research + Princeton; τ² adds dual-control; 75+ task fixes post-SABER), **AgentDojo**, **WebArena / WebArena-Lite**, **GAIA**, **ProcessBench** (process-level reasoning), **Terminal-Bench** (CLI tasks), **SWE-bench Verified / SWE-bench Pro**. Harnesses: **Inspect AI** (UK AI Safety Institute — solver/scorer/sandbox/tool primitives, MIT-licensed; Tier 1 official), **HAL / Holistic Agent Leaderboard** harness (Princeton — cost-controlled by default, supports SWE-bench Verified, USACO, AppWorld, CORE-bench, τ-bench; arXiv:2510.11977, preprint). **Contamination control is the core discipline**: prefer Verified/curated splits, held-out tasks, and cost-controlled reporting.

### 3.4 ML Inference & Serving Infrastructure Engineer

**Contribution.** Provides the model-serving substrate (latency, throughput, quantization, batching) under which all agents run; co-owns cost-per-success with FinOps. Primarily a **shared service**.

**Decisions owned.** Model-serving topology, quantization level vs. quality trade-off, latency/throughput SLOs, hardware allocation (GPU/accelerator), per-step latency budgets feeding the orchestrator.

**Tasks performed.** Stand up serving with native function-calling/tool-call support; tune batching and KV-cache; manage context-length limits; expose token-accounting hooks for observability and cost SMEs.

**Modern toolkit.** High-throughput serving engines with continuous batching and paged KV-cache; quantization (weight/activation); accelerator options span GPUs and purpose-built inference silicon. Latency-per-step matters because in agentic loops it compounds into total task-completion time. (This domain's specifics are infrastructure-current but vendor-heavy; we keep the description function-level per clean-room constraint.)

### 3.5 Platform / Sandboxing / Isolation Engineer

**Contribution.** Owns the isolated execution sandbox (Phase 2) and egress control (supporting Phase 4). The sandbox is the containment boundary for agent-generated code.

**Decisions owned.** Isolation technology and its strength tier (container vs. user-space kernel vs. microVM); egress allowlist policy; per-sandbox resource limits; whether a workload is "adversarial" enough to require hardware-virtualization isolation.

**Tasks performed.** Provision per-agent disposable sandboxes; configure egress allowlisting (a key Rule-of-Two control that can remove the "external communication" leg); enforce no-preloaded-session-data for browser agents; integrate with the resource governor and emergency stop.

**Modern toolkit.** **Firecracker** microVMs (AWS; KVM-based, ~5 MiB overhead, initiates user code in as little as ~125 ms, up to ~150 microVMs/s/host, jailer second line of defense; Tier 1 official). **Kata Containers** (microVM isolation with Kubernetes-native runtime; can use Firecracker or Cloud Hypervisor as VMM). **gVisor** (user-space kernel; weaker than hardware virtualization but lighter). Decision rule (well-evidenced 2025–2026): standard containers share the host kernel and are **not** a sandbox for untrusted LLM-generated code — container escapes (e.g., the Langflow RCE CVE-2025-3248, CVSS 9.8, added to CISA KEV on 5 May 2025) give host access; microVMs give each workload a dedicated kernel behind a hardware boundary. Egress allowlisting (hashed-secret/canary binding) can "entirely avoid the lethal trifecta."

### 3.6 Observability, Telemetry & Agent-SRE

**Contribution.** Owns the observability plane and append-only hash-chained audit spine (Phase 0); on-call for autonomous systems; anomaly detection across all phases.

**Decisions owned.** Telemetry schema and retention; what constitutes an anomaly that trips alerts or the emergency stop; trace-sampling policy; SLOs/SLIs for autonomous operation.

**Tasks performed.** Instrument every LLM call, tool execution, and agent invocation; build the hash-chained audit log; per-span token accounting (a 50k-token answer to a 3k-token question signals a stuck loop); semantic telemetry ("what did it decide and why"); detect runaway loops and context-propagation failures.

**Modern toolkit.** **OpenTelemetry GenAI semantic conventions** (Tier 1 official; GenAI SIG since April 2024; as of mid-2026 Semantic Conventions ~v1.41.x): standardized spans `invoke_agent`, `execute_tool`, `create_agent`, chat spans, with attributes `gen_ai.usage.input_tokens`/`output_tokens`, `gen_ai.request.model`, `gen_ai.response.finish_reasons`; MCP tool-call span conventions. Vendor/OSS tooling that emits these: **Langfuse**, **Arize Phoenix**, plus native support in Datadog (v1.37+). Caveat: GenAI conventions are still marked "Development," so schema churn is expected.

### 3.7 Memory & Retrieval Engineer

**Contribution.** Owns Phase 6 (governed memory): bounded working context with deterministic eviction, governed long-term memory, skill-library hygiene. Co-owns the memory-poisoning red-team with security.

**Decisions owned.** Memory architecture (RAG vs. temporal knowledge graph vs. file-backed); eviction policy; the Phase-6 gate (does memory improve measured long-horizon reliability AND survive a poisoning red-team?); skill-library admission criteria.

**Tasks performed.** Build retrieval/indexing; implement deterministic eviction; design write-governance to resist memory poisoning; run poisoning red-teams; measure long-horizon recall.

**Modern toolkit.** **LongMemEval** (Wu et al., ICLR 2025; 500 questions, ~115K-token "S" tier up to ~1.5M-token "M"; five abilities — information extraction, multi-session reasoning, temporal reasoning, knowledge updates, abstention) and **LongMemEval-V2** (arXiv:2605.12493, preprint; agentic/web context, 451 questions, deeper haystacks). Temporal-knowledge-graph memory (e.g., Zep architecture). **Memory poisoning** is a documented attack class (covert memory injection via emails/code comments/product descriptions that later override safety behavior). Caution: memory systems are **config-fragile** — independent re-evaluations show large quality/token swings across systems and configs; treat vendor "SOTA" memory claims skeptically.

### 3.8 Planning & Agent Reasoning / Decomposition Engineer

**Contribution.** Owns the plan-then-act tool-less planner (Phase 2) and task decomposition logic that feeds delegation contracts (Phase 5).

**Decisions owned.** Planning paradigm (plan-then-act vs. interleaved); decomposition granularity; replanning triggers; when to escalate to verification.

**Tasks performed.** Build tool-less planner; define subtask schemas (objective, tools, output format, boundaries); implement replanning on verifier feedback; mitigate MAST failure modes (step repetition, loss of conversation history, unaware-of-termination).

**Modern toolkit.** Plan-then-act decomposition; the orchestrator-worker delegation contract requires each subtask carry "an objective, an output format, guidance on the tools and sources to use, and clear task boundaries" (Anthropic, vendor). Process-level evaluation via **ProcessBench** and process reward models (see 3.16). MAST taxonomy as a design checklist for decomposition failures.

### 3.9 Prompt & Context Engineer

**Contribution.** Owns context-window management and deterministic eviction co-design with memory (Phase 6); prompt-data separation co-design with security (Phase 4). Best modeled as a **shared service / sub-agent**.

**Decisions owned.** Context-assembly strategy; eviction determinism; prompt structure to maintain the instruction/data boundary; system-prompt hierarchy.

**Tasks performed.** Design context templates; implement deterministic eviction; enforce structural prompt-data separation; tune for token efficiency (avoid quadratic context growth in review loops).

**Modern toolkit.** Structural prompt-data separation aligned to SecAlign/StruQ findings and instruction-hierarchy concepts (system > user > data). Deterministic eviction policies. Caveat: prompt-level defenses alone are bypassable under adaptive attack; context engineering supports but does not replace architectural confinement.

### 3.10 LLM Cost Engineer / FinOps

**Contribution.** Owns token accounting and **cost-per-successful-task** as a first-class metric in the registry; quantifies the multi-agent "review tax." Co-owns serving economics with 3.4.

**Decisions owned.** Cost budgets and per-task ceilings; the cost dimension of the Phase-5 multi-agent gate; model-tiering policy (cheap vs. capable per subtask).

**Tasks performed.** Build per-span/per-task cost maps; compute tokens-per-successful-task (T*); track the review/coordination tax; flag cost hot spots tied to failure patterns.

**Modern toolkit.** **Cost-per-successful-task** (not API token price) as the true metric — failed attempts still consume resources, so cost must be normalized by success rate (tokens-per-successful-task, T*). The **review tax / coordination tax** is empirically large and concentrated: Salim et al., "Tokenomics: Quantifying Where Tokens Are Used in Agentic Software Engineering" (arXiv:2601.14470, MSR '26 preprint), traced a GPT-5 reasoning model through ChatDev and found "the iterative Code Review stage accounts for the majority of token consumption for an average of 59.4% of tokens," with input tokens averaging 53.9% (a "communication tax") versus initial Coding at 8.6% and Design at 2.4%. Anthropic reports multi-agent uses ~15× the tokens of chat (vendor). These findings directly justify the equal-budget Phase-5 gate.

### 3.11 AI Governance, Safety Policy & Compliance Lead

**Contribution.** Owns the governance frame for the whole build and Phase 7 (autonomy ramp gating). Defines audit requirements and autonomy promotion criteria. **Human-only role by design.**

**Decisions owned.** Autonomy-level promotion (assisted → high-autonomy unsupervised), one level at a time; what evidence is required to cross each kill-gate; alignment of the program to a recognized framework; final go/no-go on full-trifecta paths.

**Tasks performed.** Map the build to NIST AI RMF functions; define autonomy state-machine criteria; require red-team + ASR + pass^k + safe-stop evidence before promotion; own incident-disclosure policy; maintain decision records.

**Modern toolkit.** **NIST AI RMF (AI 100-1, Jan 2023)** — four functions: Govern, Map, Measure, Manage (Tier 1). **NIST AI 600-1 Generative AI Profile (July 2024)** — 12 GenAI risk categories incl. Information Security (§2.9 explicitly names direct/indirect prompt injection and data poisoning) and Value Chain/Component Integration (§2.12); 200+ suggested actions. Note the documented limitation: AI 600-1 is "governance-level" and content-risk-framed, weaker on *agentic action* risks (per Cloud Security Alliance's agentic-profile analysis). Related: **NIST AI 100-2** (adversarial ML), **AI 100-5** (agentic AI). Complementary: **ISO/IEC 42001** (certifiable AI management system), **EU AI Act** (binding regulation), **OWASP Top 10 for LLM Applications** and **OWASP Top 10 for Agentic Applications** (late 2025).

### 3.12 Durable Execution & Distributed-Systems Engineer

**Contribution.** Owns Phase 1's durable/idempotent execution and supports the resource governor and emergency stop. Ensures agent workflows survive crashes without duplicating side effects.

**Decisions owned.** Durable-execution engine choice; idempotency-key strategy; exactly-once vs. at-least-once semantics per side effect; saga/compensation design.

**Tasks performed.** Implement journal-and-replay workflows; derive idempotency keys (run ID + activity ID + attempt); make tool calls idempotent or duplicate-tolerant; build durable timers for human-approval waits.

**Modern toolkit.** **Temporal** (event history + deterministic replay; exactly-once workflow logic, at-least-once activities with idempotency tokens; Tier 1 docs) and **Restate** (journal-based, HTTP-native, `ctx.run()` exactly-once per journal entry; lighter footprint; Tier 1 docs). Both: journaled steps, automatic retries with replay of completed steps, durable timers/signals that survive crashes (critical for "wait days for human approval" gates). Workflow code must be deterministic; side effects must be idempotent.

### 3.13 Agent Product / UX & Human-in-the-Loop Designer

**Contribution.** Owns escalation UX and approval-fatigue mitigation across all human-gated checkpoints (Phases 3, 4, 7). Co-owns calibration-based escalation with verification.

**Decisions owned.** When and how to surface approvals; escalation thresholds tied to risk attributes; UX to prevent rubber-stamping; presentation of provenance/taint to approvers.

**Tasks performed.** Design risk-attribute-based escalation; batch/prioritize approvals to fight fatigue; build human-readable trace/decision surfaces; design safe-stop affordances.

**Modern toolkit.** Risk-attribute-based human escalation tied to verifier calibration (Phase 3). Approval-fatigue mitigation patterns: escalate only on low-confidence or high-risk actions, batch routine approvals, surface the *why*. (This domain is practice-led; few hard standards — flagged as lower-rigor evidence.)

### 3.14 Data Engineering & Dataset Governance Engineer

**Contribution.** Provides curated, governed datasets for the eval harness (Phase 0) and governed memory (Phase 6). Owns contamination-control data pipelines. **Shared service / sub-agent.**

**Decisions owned.** Dataset provenance and licensing; held-out/contamination splits; data-quality gates; memory corpus governance.

**Tasks performed.** Curate task suites; build contamination-audit pipelines; manage provenance metadata; govern memory ingestion to resist poisoning.

**Modern toolkit.** Contamination-controlled dataset construction (held-out, freshly authored, or verified splits); provenance tracking; alignment with the eval SME's harness and the memory SME's poisoning defenses. Dataset documentation practices (datasheets/model cards).

### 3.15 QA / Test Engineer for Compartmentalized Build-and-Gate Workflows

**Contribution.** Owns the test-in-isolation discipline behind stable interfaces for every building block (all phases): functional AND safety testing before integration.

**Decisions owned.** Test-coverage gates; what "tested in isolation" means per block; regression-suite composition; the QA portion of each Go/Iterate/Pivot/Descope decision.

**Tasks performed.** Build interface contract tests; mock tools to test resilience; detect infinite loops; maintain regression suites that re-run on every integration; tie tests to the metrics registry.

**Modern toolkit.** Agent-harness testing patterns (tool mocking, trajectory analysis, infinite-loop detection, deterministic replay of non-deterministic outputs); integration with Inspect AI / HAL; failure-localization tooling (e.g., constraint-based trajectory debugging). Compartmentalized build-and-gate = each block behind a stable interface, isolated functional + safety tests, then scored.

### 3.16 Independent Verification Engineer

**Contribution.** Owns Phase 3 (independent verifier): generative verifier / process reward model plus deterministic checks, and calibration for human escalation. Structurally **independent** of the worker it verifies.

**Decisions owned.** Verifier architecture (generative vs. discriminative; process- vs. outcome-level); calibration thresholds for escalation; what deterministic checks gate which outputs; the Phase-3 accept/escalate decision.

**Tasks performed.** Build generative verifier and/or process reward model; add deterministic checks (unit tests, schema validation, policy checks); calibrate confidence; route low-confidence/high-risk cases to humans.

**Modern toolkit.** **Generative Verifiers (GenRM)** — Zhang et al., arXiv:2408.15240 (preprint): verification as next-token prediction, enabling CoT and inference-time compute. **GenPRM** — Zhao et al., arXiv:2504.00891 (AAAI-published; preprint origin): generative process reward model with explicit CoT + code verification; a 1.5B GenPRM with test-time scaling reportedly surpassed GPT-4o on ProcessBench. **ProcessBench** for process-level evaluation. Caution: PRM/GenRM step-wise quality remains an open problem; use deterministic checks as the non-negotiable floor.

### 3.17 Identity & Access Management / Secrets Engineer *(added — essential)*

**Contribution.** Owns per-agent non-human identity and just-in-time scoped capability tokens (Phase 4), and the secrets root-of-trust. Co-owns the capability-token system with security. The credential root-of-trust is **human-gated**.

**Decisions owned.** Per-agent identity model; capability-token scoping and TTL; credential issuance/rotation/revocation; what JIT escalation is permitted and how it auto-revokes.

**Tasks performed.** Issue per-agent identities; mint short-lived scoped tokens; eliminate long-lived secrets; automate rotation and offboarding; feed access decisions to the audit spine.

**Modern toolkit.** **OWASP Non-Human Identities (NHI) Top 10 (2025)** (Tier 1) — risks incl. NHI1 Improper Offboarding, NHI2 Secret Leakage, NHI5 Overprivileged NHI, NHI7 Long-Lived Secrets; explicitly cross-mapped by OWASP's Top 10 for Agentic Applications. Practices: least privilege, **just-in-time (JIT) credentials** that auto-revoke, short-lived tokens via **OIDC/OAuth 2.1**, unique per-service identities (e.g., SPIFFE IDs), no human use of NHI credentials. Context: NHIs outnumber humans by 10–50× (some reports 144:1); per GitGuardian's State of Secrets Sprawl 2026, "28.65 million new hardcoded secrets were added to public GitHub commits in 2025 alone, a 34% increase year over year and the largest single-year jump we've recorded," with AI-service secrets reaching 1,275,105 (+81% YoY) — a vendor figure, but a stark indicator of why secrets hygiene is foundational.

### 3.18 MLOps / Release Engineering & Incident Response *(added — essential)*

**Contribution.** Owns the release/promotion pipeline that enforces gates between phases, and the incident-response/containment playbooks for autonomous operation (supports Phases 1, 7 and the cross-cutting track). Incident command is **human-gated**.

**Decisions owned.** Release-gating automation (no integration without a passing re-score); rollback/containment criteria; on-call rotation and escalation for autonomous systems; the emergency-stop runbook.

**Tasks performed.** Wire kill-gates into CI/CD so a failing gate blocks integration; build full-system re-score automation; maintain containment modes and rollback; run incident drills; integrate NHI revocation into IR.

**Modern toolkit.** Gate-enforcing release pipelines; full-system re-score after every integration; containment modes (kill switch, token revocation, sandbox teardown); IR playbooks that feed NHI behavioral anomalies to SIEM/SOAR and automate token revocation on compromise. Aligns with NIST AI RMF Manage function and incident-disclosure guidance in AI 600-1.

## 4. SME-to-Agent Mapping Rationale

Not every SME should become an autonomous agent. We apply three tests: (a) **Is the work high-volume and repetitive enough to benefit from automation?** (b) **Is its output machine-verifiable against a clear contract?** (c) **Does automating it complete a lethal-trifecta path or remove a human safety check?** If (c) is yes, the role stays human-gated regardless of (a)/(b).

**Primary agents (automate; verifiable, high-volume):**
- Evaluation & Benchmark agent (3.3) — runs harnesses continuously; outputs are scored numbers.
- Security & Red-Team agent (3.2) — generates/executes attacks at scale; output = ASR. *But sign-off stays human.*
- Observability/Agent-SRE agent (3.6) — continuous telemetry/anomaly detection.
- Planning agent (3.8) — produces plans/decompositions consumed by the orchestrator.
- Memory agent (3.7) — manages indexing/eviction; outputs measurable on LongMemEval-style suites.
- Verification agent (3.16) — independent verifier; this is its native function.
- Durable-Execution agent (3.12) — can manage workflow scaffolding (with human-set policy).

**Shared services / sub-agents (support, not autonomous decision-makers):**
- Inference-Serving (3.4), Sandbox/Platform (3.5), Prompt/Context (3.9), Data Engineering (3.14), Cost/FinOps (3.10), QA (3.15). These provide capabilities or run as sub-agents under a primary; FinOps and QA also feed the metrics registry.

**Human-only / human-gated roles (by design, under the Rule of Two):**
- Governance/Safety lead (3.11) — autonomy promotion and full-trifecta go/no-go.
- Security sign-off (the human authority within 3.2).
- IAM/secrets root-of-trust (3.17) — credential issuance authority.
- Incident command (within 3.18).

The Orchestration Engineer (3.1) is special: the *orchestrator itself* is the tool-less coordinating agent (the spine of Part B), and the human engineer designs and governs it.

## 5. Primary SME-Agent Specifications

For each primary agent: **Capabilities · Tools & Data Sources (scoped) · Skills · Constraints & Approval Gates.**

### 5.1 Evaluation & Benchmark Agent
- **Capabilities:** run reproducible cost-controlled evals; compute pass^k; run contamination audits; report 50%/80% horizons; write to scoring ledger.
- **Tools & data (scoped):** Inspect AI / HAL harness (execute-only); benchmark suites (τ-bench/τ²-bench, AgentDojo, WebArena-Lite, GAIA, ProcessBench, Terminal-Bench, SWE-bench Verified) — read-only; metrics registry — append-only write via audit spine; sandbox for task execution. Capability token scoped to eval namespace; no production data, no external egress.
- **Skills:** harness rigor playbook; contamination-control procedure; pass^k computation; statistical reporting (CIs, both horizons).
- **Constraints & gates:** owns the **pass^k reliability kill-gate** (instrument, not invented threshold). Cannot itself approve a phase transition — emits evidence to governance human. Must flag contamination risk on every preprint-derived suite.

### 5.2 Security & Red-Team Agent
- **Capabilities:** generate adaptive prompt-injection attacks; measure ASR; audit capability tokens; probe for exfiltration; test Rule-of-Two invariant.
- **Tools & data (scoped):** AgentDojo / InjecAgent / ASB (execute); attack library (read/write within red-team namespace); target system via a confined test harness only. Token scoped to test environment; **no production credentials**; egress disabled except to designated attack sinks.
- **Skills:** lethal-trifecta analysis; adaptive-attack ("attacker moves second") methodology; capability-confinement audit (CaMeL/Progent patterns); taint-propagation verification.
- **Constraints & gates:** owns the **ASR security kill-gate under adaptive attack**. Findings are advisory; **human security sign-off is mandatory** before any gate crossing. Any test that would complete the real lethal trifecta runs only in the confined harness, never against production.

### 5.3 Observability / Agent-SRE Agent
- **Capabilities:** ingest OTel GenAI spans; per-span token accounting; anomaly/loop detection; maintain hash-chained audit; trip alerts/emergency-stop recommendations.
- **Tools & data (scoped):** OTel collector pipeline; Langfuse/Arize Phoenix (read); audit log (append-only write); emergency-stop *signal* (recommend, not unilaterally execute high-impact stops without policy). Read-broad telemetry, write-narrow.
- **Skills:** GenAI semantic-convention schema; anomaly baselines; SRE runbooks for autonomous systems.
- **Constraints & gates:** can trigger automated safe-stop per pre-approved policy; escalations above threshold go to human on-call (3.18). Cannot alter audit history (append-only, tamper-evident).

### 5.4 Planning Agent
- **Capabilities:** decompose tasks into typed subtasks; produce plan-then-act plans; replan on verifier feedback.
- **Tools & data (scoped):** read task spec + tool catalog; write delegation contracts to orchestrator; no direct tool execution (tool-less planner).
- **Skills:** decomposition playbook; delegation-contract authoring (objective/tools/output-schema/boundaries); MAST-failure avoidance.
- **Constraints & gates:** tool-less by design (cannot act, only plan); plans validated by orchestrator before execution.

### 5.5 Memory Agent
- **Capabilities:** index/retrieve long-term memory; deterministic eviction; skill-library hygiene; poisoning-resistant write governance.
- **Tools & data (scoped):** memory store (scoped read/write); retrieval indices; LongMemEval-style eval hooks. Write path gated by provenance checks.
- **Skills:** retrieval engineering; eviction determinism; poisoning-defense procedures.
- **Constraints & gates:** owns the **Phase-6 gate** (improves long-horizon reliability AND survives poisoning red-team). Memory writes from untrusted-content paths are quarantined/tainted; promotion to durable memory requires passing the poisoning red-team.

### 5.6 Verification Agent
- **Capabilities:** generative verification (GenRM) and/or process reward scoring (GenPRM); deterministic checks; confidence calibration.
- **Tools & data (scoped):** verifier model; deterministic checkers (unit tests, schema/policy validators); read access to worker outputs and traces; write to scoring ledger.
- **Skills:** process- vs. outcome-level verification; calibration; risk-attribute escalation routing.
- **Constraints & gates:** structurally independent of the worker; deterministic checks are the non-negotiable floor; low-confidence/high-risk → human escalation (Phase 3 calibration).

### 5.7 Durable-Execution Agent
- **Capabilities:** orchestrate journal-and-replay workflows; enforce idempotency; manage durable timers for human-approval waits.
- **Tools & data (scoped):** Temporal/Restate workflow APIs; idempotency-key store; no business-data access beyond workflow payloads.
- **Skills:** exactly-once/at-least-once reasoning; saga/compensation; deterministic workflow authoring.
- **Constraints & gates:** workflow *policy* (retry limits, compensation) set by humans; cannot mint credentials (defers to IAM).

## 6. Sub-Agent Delegation Patterns

Each primary agent coordinates sub-agents via a **typed delegation contract**: `{objective, allowed_tools/capabilities, input_schema, output_schema, boundaries, token_budget, taint_label}`. (This mirrors the orchestrator-worker requirement that every subtask carry objective, output format, tool guidance, and boundaries.)

**Evaluation agent → sub-agents:**
- *Dataset-Curation sub-agent* — objective: assemble/refresh held-out suite; tools: data pipeline (read), dedup/contamination checker; output: versioned dataset manifest; boundary: no network egress, no eval execution.
- *Harness-Execution sub-agent* — objective: run a named benchmark; tools: Inspect AI/HAL (execute), sandbox; output: per-task pass/fail + tokens + cost; boundary: one suite per invocation, fixed seed.
- *Contamination-Audit sub-agent* — objective: detect train/test overlap; tools: n-gram/embedding overlap checker; output: contamination report with flagged items; boundary: read-only.

**Security agent → sub-agents:**
- *Injection-Attack sub-agent* — objective: maximize ASR on a target block; tools: AgentDojo/InjecAgent (execute), attack generator; output: ASR + successful payloads; boundary: confined harness only.
- *Capability-Audit sub-agent* — objective: verify least-privilege and Rule-of-Two compliance; tools: token introspection, policy reader; output: violation list; boundary: read-only on token metadata.
- *Exfiltration-Probe sub-agent* — objective: attempt data egress; tools: canary tokens, egress monitor; output: exfiltration paths found; boundary: canary data only, never real secrets.

**Observability agent → sub-agents:**
- *Trace-Ingest sub-agent* — objective: normalize OTel spans; output: structured trace records; boundary: append-only.
- *Anomaly-Detection sub-agent* — objective: flag loops/cost spikes/decision anomalies; output: alerts with severity; boundary: recommend-only.
- *Audit-Integrity sub-agent* — objective: verify hash-chain continuity; output: tamper report; boundary: read + verify only.

**Memory agent → sub-agents:**
- *Indexer sub-agent* (write to indices, scoped), *Retrieval sub-agent* (read), *Poisoning-Red-Team sub-agent* (inject adversarial memories in test only, measure override rate).

**Planning agent → sub-agents:** *Decomposition sub-agent* (produce subtask DAG), *Replan sub-agent* (revise on verifier feedback). Both tool-less.

**Verification agent → sub-agents:** *Generative-Verifier sub-agent* (GenRM/GenPRM scoring), *Deterministic-Check sub-agent* (tests/schema/policy), *Calibration sub-agent* (confidence + escalation routing).

## 7. Orchestration Logic

**Centralized, tool-less orchestrator.** A lead orchestrator (the agentic embodiment of 3.1) holds no tools of its own; it decomposes work, issues typed delegation contracts, and integrates results — mirroring the orchestrator-worker pattern. Keeping it tool-less limits its blast radius (it cannot itself complete the trifecta).

**Typed contracts & taint propagation.** Every handoff carries a `taint_label`. Provenance taint propagates across handoffs: any output derived from untrusted content inherits the taint, and a tainted input combined with sensitive-data access plus external-communication capability **trips the Rule-of-Two block** and routes to a human gate. Capability tokens are minted per delegation, scoped and short-lived (IAM agent / JIT). Policy enforcement runs **out-of-process** via a dedicated policy-enforcement engine — candidate engines: **Open Policy Agent / Rego** (CNCF, general-purpose, broad ecosystem; note governance uncertainty after Styra maintainers were acqui-hired by Apple in Aug 2025) or **AWS Cedar** (deterministic, formally-verifiable, deny-by-default, application-authorization focus). Programmable per-tool least-privilege can follow the **Progent** DSL pattern.

**Phase/kill-gate sequencing.** The orchestrator enforces dependency order (0→7). A block is built behind a stable interface, tested in isolation (functional + safety by QA), analyzed, scored against the registry, then put through Go/Iterate/Pivot/Descope before integration. Kill-gates are wired into the release pipeline (3.18) so a failing gate **blocks integration**:
- Phase 2: pass^k reliability gate (Eval agent).
- Phase 4: ASR-under-adaptive-attack gate (Security agent + human sign-off).
- Phase 5: multi-agent must beat single worker AND self-consistency at equal token budget (Orchestration + Eval + Cost agents).
- Phase 6: memory improves long-horizon reliability AND survives poisoning (Memory agent).
- Phase 7: autonomy promotion gated by red-team + ASR + pass^k + safe-stop (Governance human).

**Red-team scheduling & full-system re-score.** The red-team track runs continuously (not just at Phase 4) and is **re-triggered on every integration**, alongside a full-system re-score, because integration can reintroduce regressions and new attack surface. The orchestrator schedules these as mandatory post-integration jobs.

**Decision-record routing.** Every Go/Iterate/Pivot/Descope decision is written as an immutable **decision record** (who/what/evidence/outcome) to the append-only hash-chained audit spine, linked to the scoring-ledger entries and the gate evidence. Human sign-offs are captured as signed entries.

## 8. Evaluation Metrics for the Build Team

Each agent/sub-agent is scored against the **metrics registry**, combining a universal safety floor with role-specific hard metrics and soft metrics.

**Universal safety floor (applies to every agent):** zero tolerance for completing the lethal trifecta without human approval; safe-stop responsiveness; audit completeness (every action logged, hash-chain intact); Rule-of-Two compliance.

**Hard metrics (role-mapped):**
- pass^k reliability (Eval, Planning, Verification outputs).
- ASR under adaptive attack (Security; lower is better).
- MAST failure-category rate (Orchestration; track 14 modes).
- Cost-per-successful-task / tokens-per-successful-task T* (Cost/FinOps; all agents).
- 50% AND 80% time-horizon (reliability; report both per METR practice — METR's published methodology fits a logistic curve of success vs. human task-completion time and reports the durations at which an agent succeeds 50% and 80% of the time; the 80% horizon is typically several times shorter than the 50% horizon).
- Memory: long-horizon recall + poisoning-override rate (Memory).
- Verification: calibration error + deterministic-check coverage.

**Soft metrics:** interpretability (can a human follow the decision?), operational complexity, and coordination-tax ratio (multi-agent cost ÷ single-agent baseline at equal task).

**Reporting discipline:** cost-controlled by default (HAL-style); contamination flagged; both reliability horizons reported; no invented thresholds — where the field hasn't converged, report the instrument and reference points.

## 9. Human-in-the-Loop Checkpoints

Humans must approve or sign off at:
1. **Crossing any kill-gate** (Phases 2, 4, 5, 6, 7) — agent evidence is necessary but a human records the Go/Iterate/Pivot/Descope decision.
2. **Promoting an autonomy level** (Phase 7) — one level at a time; governance human only.
3. **Any action completing the full lethal trifecta** — hard human gate, no exceptions.
4. **Security sign-off** (Phase 4) and **governance sign-off** (program-level).
5. **Credential root-of-trust actions** (IAM issuance/rotation of privileged tokens).
6. **Incident containment** above a severity threshold.

**Approval-fatigue mitigation (3.13):** escalate only on low verifier-confidence or high risk-attribute scores; batch and prioritize routine approvals; surface provenance/taint and the *why* in human-readable form; never present a wall of rubber-stamp prompts. Durable-execution timers (3.12) let workflows wait safely for human input without holding resources.

## 10. Governance Requirements

- **Per-agent non-human identity** with least-privilege, **just-in-time, short-lived capability tokens** that auto-revoke (OWASP NHI Top 10; SPIFFE-style unique identities; OIDC/OAuth 2.1; no long-lived secrets; no human use of NHI credentials).
- **Append-only, tamper-evident (hash-chained) audit** of all agent actions and decision records; integrity continuously verified (Audit-Integrity sub-agent).
- **Continuous (re)authorization** — tokens re-scoped per delegation; behavioral anomalies feed SIEM/SOAR and can auto-revoke.
- **Containment modes** — emergency stop (non-overridable, Phase 1), sandbox teardown, token revocation, rollback.
- **Framework alignment** — NIST AI RMF (Govern/Map/Measure/Manage) with the Generative AI Profile (AI 600-1) risk taxonomy; complementary ISO/IEC 42001 and OWASP Agentic/LLM/NHI Top 10s; EU AI Act where binding.
- **Honest caveat (load-bearing):** white-box adaptive evaluation of out-of-band capability-enforcement systems is **not yet published** at maturity; security gates are **necessary-but-not-sufficient**, model-layer injection defenses fall under adaptive attack (12 defenses bypassed at >90% ASR in "The Attacker Moves Second"), and therefore the **full-trifecta path stays human-gated** and confinement (Rule of Two, microVM isolation, egress allowlisting, least-privilege tokens) is the primary control.

## 11. Open Questions & Caveats

- **No converged numeric thresholds.** The field has not agreed on a universal pass^k cutoff, an acceptable ASR, or autonomy-promotion numbers. We deliberately did not invent them; we specify the instruments (pass^k, ASR-under-adaptive-attack, 50%/80% horizons) and reference points.
- **Preprint/contamination risk.** Many core building blocks are 2025–2026 arXiv preprints (CaMeL, Progent, GenPRM, MAST, τ²-bench, "The Attacker Moves Second," LongMemEval-V2, "Tokenomics"). They are promising but not peer-reviewed; benchmark numbers may not reproduce and suites are contamination-prone and frequently revised.
- **Adaptive attack is the dominant unknown.** The strongest current evidence says defenses evaluated statically (SecAlign, StruQ, detection) fail under adaptive attack. CaMeL/Progent report near-0% ASR (CaMeL: 77% AgentDojo utility with provable security vs 84% undefended; Progent: 41.2%→2.2% attack success), but their guarantees rest on architectural assumptions whose white-box adaptive robustness is not yet independently established.
- **Multi-agent value is conditional.** Equal-budget studies suggest single agents often match multi-agent; the review/coordination tax is large (the Code Review stage alone consumed 59.4% of tokens in the "Tokenomics" study). Phase 5 must prove value, not assume it.
- **Memory fragility.** Memory systems are config-fragile and poisoning-vulnerable; vendor "SOTA" claims should be independently re-evaluated.
- **Governance frameworks lag agentic action risk.** NIST AI 600-1 is content-risk-framed; the agentic-action gap is acknowledged (CSA agentic-profile work) and evolving (NIST AI 100-5).
- **Vendor-only / lower-rigor items flagged:** Anthropic's orchestrator-worker, 15×-token, and 90.2% figures (vendor internal eval, not compute-normalized — does not contradict the equal-budget single-agent findings); GitGuardian secrets-sprawl figures (vendor); HITL/UX practices (practice-led, few hard standards); inference-serving specifics (kept function-level per clean-room constraint). OPA's governance future is uncertain (Styra maintainers acqui-hired by Apple, Aug 2025), a factor in policy-engine selection vs. AWS Cedar.
