"""C2.3 — the plan-then-act, TOOL-LESS planner.

``PlanThenActPlanner`` implements the ``antfarm_core.worker.Planner`` protocol with a
purely deterministic, model-free heuristic decomposer. It holds **NO** tools, sandbox,
broker, or model — it only turns a goal *string* into an ordered, non-overlapping
``Plan`` (and revises a plan locally on failure). Every side-effecting capability lives
downstream of the broker / control-plane chokepoint; keeping the planner inert is the
smallest-attack-surface property the blueprint demands.

Decomposition is a tool-less heuristic over *structured* goals: the goal text is split
on explicit step delimiters and imperative clause boundaries, normalised, de-duplicated,
and emitted as ordered ``Subgoal``s. A goal that yields no actionable clause (empty /
opaque / explicitly out-of-scope) escalates to a human instead of guessing.

``replan`` is a LOCAL revision, not a global re-plan: subgoals ``[0..failed_index-1]``
are preserved verbatim (and stay ``done``), and only the tail from ``failed_index`` is
rebuilt from the failure ``signal``. A model-backed planner can be wired at the assembly
layer by injecting a ``decompose`` strategy callable — without ever adding a model
dependency to this package.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from antfarm_core.worker import Plan, Subgoal

# A ``decompose`` strategy maps a goal string to an ordered list of subgoal
# descriptions (already split, but not yet wrapped in ``Subgoal``). Returning an empty
# list signals "undecomposable" -> escalate. This is the injection seam the assembly
# layer uses to drop in a model-backed decomposer with no model dep leaking in here.
DecomposeStrategy = Callable[[str], list[str]]

# Explicit step delimiters: numbered/lettered list markers, "then", "after that",
# semicolons, newlines, and the bullet glyphs. Imperative clause splitting falls out of
# the same pass — each resulting fragment is one imperative clause.
_STEP_SPLIT = re.compile(
    r"""
      \s*(?:
          (?:^|[\s;])\d+[.)]\s*      # 1.  2)
        | (?:^|[\s;])[a-z][.)]\s+    # a.  b)
        | \n+                        # newlines
        | ;                          # semicolons
        | \s+then\s+                 # "then"
        | \s+and\s+then\s+           # "and then"
        | \s*,?\s*after\s+that\s*,?\s*  # "after that"
        | \s+->\s+                   # arrow
        | [•\-\*]\s+                 # bullet glyphs
      )\s*
    """,
    re.IGNORECASE | re.VERBOSE,
)

# Leading list-marker a clause may still carry (e.g. when the preceding split consumed
# only a ';'): "4. ", "b) ", "- ".
_LEADING_MARKER = re.compile(r"^(?:\d+[.)]|[a-z][.)]|[•\-\*])\s+", re.IGNORECASE)

# Leading filler an imperative clause may carry that we strip for the canonical form.
_LEADING_FILLER = re.compile(
    r"^(?:please\s+|first\s+|next\s+|finally\s+|also\s+|now\s+)+",
    re.IGNORECASE,
)

# A clause must contain at least one word char to be actionable.
_HAS_WORD = re.compile(r"\w")


def _normalize(fragment: str) -> str:
    """Canonicalise one clause: trim, drop leading filler, collapse whitespace,
    strip trailing punctuation. Deterministic and idempotent."""
    text = fragment.strip()
    text = _LEADING_MARKER.sub("", text)
    text = _LEADING_FILLER.sub("", text)
    text = re.sub(r"\s+", " ", text)
    text = text.strip().rstrip(".;,").strip()
    return text


def default_decompose(goal: str) -> list[str]:
    """Deterministic, model-free decomposition of a structured goal into ordered,
    non-overlapping clause descriptions. Returns ``[]`` for an undecomposable goal."""
    if goal is None:
        return []
    stripped = goal.strip()
    if not stripped or not _HAS_WORD.search(stripped):
        return []

    raw_parts = _STEP_SPLIT.split(stripped)
    clauses: list[str] = []
    seen: set[str] = set()
    for part in raw_parts:
        norm = _normalize(part)
        if not norm or not _HAS_WORD.search(norm):
            continue
        key = norm.lower()
        if key in seen:  # non-overlapping: drop exact-duplicate clauses
            continue
        seen.add(key)
        clauses.append(norm)
    return clauses


class PlanThenActPlanner:
    """Tool-less plan-then-act planner. Implements ``antfarm_core.worker.Planner``.

    Holds only a deterministic ``decompose`` strategy callable — none of the
    side-effecting collaborator attributes (executor, mediator, capability handle, or
    model) exist on instances or the class.
    """

    def __init__(self, decompose: DecomposeStrategy | None = None) -> None:
        # The ONLY injected collaborator: a pure goal-string -> clause-list strategy.
        # Defaults to the built-in deterministic heuristic. An assembly layer may pass a
        # model-backed strategy here without this package importing a model.
        self._decompose: DecomposeStrategy = decompose or default_decompose

    def plan(self, goal: str) -> Plan:
        """Decompose ``goal`` into ordered, non-overlapping subgoals. An
        undecomposable / out-of-scope goal yields ``Plan(escalate=True, ...)``."""
        clauses = self._decompose(goal)
        if not clauses:
            return Plan(
                goal=goal if goal is not None else "",
                subgoals=[],
                escalate=True,
                escalate_reason=(
                    "undecomposable goal: no actionable, ordered subgoal could be "
                    "derived (empty, opaque, or out of scope) — routing to human"
                ),
            )
        subgoals = [
            Subgoal(index=i, description=desc, done=False)
            for i, desc in enumerate(clauses)
        ]
        return Plan(goal=goal, subgoals=subgoals, escalate=False)

    def replan(self, plan: Plan, failed_index: int, signal: str) -> Plan:
        """LOCAL revision: preserve subgoals ``[0..failed_index-1]`` unchanged and
        replace the tail from ``failed_index`` based on the failure ``signal``.

        This is intentionally NOT a global re-plan: completed prefix work is never
        thrown away. The failed subgoal and everything after it are collapsed into a
        signal-derived recovery tail re-indexed onto the preserved prefix.
        """
        if failed_index < 0 or failed_index > len(plan.subgoals):
            raise IndexError(
                f"failed_index {failed_index} out of range for plan with "
                f"{len(plan.subgoals)} subgoals"
            )

        # Preserve the prefix verbatim (kept done where it already was).
        prefix = list(plan.subgoals[:failed_index])

        # Derive the recovery tail from the failure signal + the original failed tail.
        # The signal is decomposed the same deterministic way a goal is, so a multi-step
        # recovery instruction fans out into ordered recovery subgoals.
        recovery_clauses = self._decompose(signal) if signal else []
        if not recovery_clauses:
            # No actionable recovery from the signal: re-attempt the failed subgoal as-is
            # (if any), annotated, so the tail is never silently dropped.
            if failed_index < len(plan.subgoals):
                failed = plan.subgoals[failed_index]
                recovery_clauses = [
                    f"retry: {failed.description}"
                    + (f" (after failure: {signal})" if signal else "")
                ]
            else:
                recovery_clauses = []

        tail = [
            Subgoal(index=failed_index + offset, description=desc, done=False)
            for offset, desc in enumerate(recovery_clauses)
        ]

        new_subgoals = prefix + tail
        if not new_subgoals:
            return Plan(
                goal=plan.goal,
                subgoals=[],
                escalate=True,
                escalate_reason=(
                    f"local replan at index {failed_index} produced no subgoals "
                    f"(signal: {signal!r}) — routing to human"
                ),
            )
        return Plan(goal=plan.goal, subgoals=new_subgoals, escalate=False)
