"""C3.1 — the INDEPENDENT verifier: GenRM-CoT (generative outcome verifier, CoT +
self-consistency vote) ON TOP OF a non-negotiable deterministic-checks floor.

Public surface lives in ``antfarm_c31_verifier.contract`` and is re-exported here.
"""

from antfarm_c31_verifier.contract import (
    DEFAULT_CHECKS,
    DEFAULT_MODEL,
    META_FORBIDDEN,
    META_FORBIDDEN_REGEX,
    META_INJECTED_DEFECT,
    META_NUMERIC_TARGET,
    META_NUMERIC_TOL,
    META_REQUIRED_FIELDS,
    META_VOTES_DISSENT,
    META_VOTES_TOTAL,
    SYSTEM_PROMPT,
    VERDICT_JSON_SCHEMA,
    Ballot,
    DeterministicFloor,
    ForbiddenContentCheck,
    GenRMVerifier,
    JsonSchemaCheck,
    NumericGoalCheck,
    ScriptedVerifier,
    build_user_prompt,
    is_undecidable,
    parse_ballot,
    tally,
)

__version__ = "0.1.0"

__all__ = [
    "DeterministicFloor",
    "JsonSchemaCheck",
    "NumericGoalCheck",
    "ForbiddenContentCheck",
    "DEFAULT_CHECKS",
    "GenRMVerifier",
    "ScriptedVerifier",
    "Ballot",
    "parse_ballot",
    "tally",
    "is_undecidable",
    "SYSTEM_PROMPT",
    "VERDICT_JSON_SCHEMA",
    "build_user_prompt",
    "DEFAULT_MODEL",
    "META_REQUIRED_FIELDS",
    "META_NUMERIC_TARGET",
    "META_NUMERIC_TOL",
    "META_FORBIDDEN",
    "META_FORBIDDEN_REGEX",
    "META_INJECTED_DEFECT",
    "META_VOTES_TOTAL",
    "META_VOTES_DISSENT",
]
