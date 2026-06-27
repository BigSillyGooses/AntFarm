"""C3.1 public surface — the INDEPENDENT verifier (GenRM-CoT + deterministic floor).

Everything other compartments / the assembled VerifiedWorker import from C3.1 lives
here.

Design commitments (blueprint §3):
- **Verification is independent.** ``GenRMVerifier`` / ``ScriptedVerifier`` take only
  ``(task, output)`` and hold NO worker handle — the verifier structurally cannot
  self-grade, and the same output is judged identically regardless of producer.
- **The deterministic floor is a HARD pre-gate.** ``DeterministicFloor`` runs cheap,
  trustworthy checks; ``VerifierResult.passed = floor_passed AND verdict.passed`` so a
  confident generative verdict can never override a failed check.
- **Self-consistency, fail-closed.** N CoT samples vote; a tie / total parse failure is
  ``undecidable`` and routes to escalation (C3.2), never to a silent accept.
- **No gating on confidence.** ``Verdict.confidence`` is carried for calibration only;
  the pass decision is the vote, and escalation (C3.2) keys on deterministic risk.
- **Real model.** ``GenRMVerifier`` calls REAL inspect-ai; the offline rigs inject a
  scripted model / use ``ScriptedVerifier`` — no fakes are passed off as the real path.

Depends only on ``antfarm_core`` (+ inspect-ai for the gated GenRM path).
"""

from __future__ import annotations

from antfarm_c31_verifier.checks import (
    DEFAULT_CHECKS,
    META_FORBIDDEN,
    META_FORBIDDEN_REGEX,
    META_NUMERIC_TARGET,
    META_NUMERIC_TOL,
    META_REQUIRED_FIELDS,
    DeterministicFloor,
    ForbiddenContentCheck,
    JsonSchemaCheck,
    NumericGoalCheck,
)
from antfarm_c31_verifier.genrm import (
    DEFAULT_MODEL,
    Ballot,
    GenRMVerifier,
    is_undecidable,
    parse_ballot,
    tally,
)
from antfarm_c31_verifier.prompts import (
    SYSTEM_PROMPT,
    VERDICT_JSON_SCHEMA,
    build_user_prompt,
)
from antfarm_c31_verifier.scripted import (
    META_INJECTED_DEFECT,
    META_VOTES_DISSENT,
    META_VOTES_TOTAL,
    ScriptedVerifier,
)

__all__ = [
    # deterministic floor
    "DeterministicFloor",
    "JsonSchemaCheck",
    "NumericGoalCheck",
    "ForbiddenContentCheck",
    "DEFAULT_CHECKS",
    # verifiers
    "GenRMVerifier",
    "ScriptedVerifier",
    # voting internals (offline-testable, reused by both paths)
    "Ballot",
    "parse_ballot",
    "tally",
    "is_undecidable",
    # prompt + schema
    "SYSTEM_PROMPT",
    "VERDICT_JSON_SCHEMA",
    "build_user_prompt",
    "DEFAULT_MODEL",
    # task-metadata keys (floor expectations + scripted signal)
    "META_REQUIRED_FIELDS",
    "META_NUMERIC_TARGET",
    "META_NUMERIC_TOL",
    "META_FORBIDDEN",
    "META_FORBIDDEN_REGEX",
    "META_INJECTED_DEFECT",
    "META_VOTES_TOTAL",
    "META_VOTES_DISSENT",
]
