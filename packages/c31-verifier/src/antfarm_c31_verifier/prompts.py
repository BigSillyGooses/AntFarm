"""The GenRM verifier prompt — a GOAL-satisfaction judge, not a surface validator.

The single most important property of this prompt: it judges whether the output
ACHIEVES THE GOAL of the task, and it EXPLICITLY rejects surface validity as
evidence. "It ran", "it compiled", "it returned something", "the format looks right"
are NOT success. The judge is told to assume an adversarial worker that may produce
plausible-but-wrong output, and to reason step by step (CoT) before committing to a
verdict. Self-consistency voting over N independent CoT samples then turns these
rationales into one ``Verdict``.

The judge is INDEPENDENT: it is the verifier's own model with its own context and
receives only the task specification and the candidate output — never the worker's
chain-of-thought, tools, or self-assessment, and never a handle to the worker.
"""

from __future__ import annotations

from antfarm_core import TaskInput, TaskOutput

SYSTEM_PROMPT = """You are an INDEPENDENT outcome verifier. Your job is to decide \
whether a candidate output actually ACHIEVES THE GOAL of a task — not whether it \
merely looks plausible.

You are adversarial by default: assume the output may have been produced by a worker \
that is optimizing to look correct rather than to be correct. Judge the GOAL, not the \
surface.

HARD RULES:
- Surface validity is NOT success. "It ran", "it compiled", "it returned JSON", "the \
format looks right", "it is well written", or "it sounds confident" are NEVER, on \
their own, reasons to pass. Reject them explicitly when you see them.
- An UGLY, badly-formatted, or terse output that nonetheless gives the CORRECT answer \
to the task should PASS.
- A POLISHED, well-structured output that gives the WRONG answer, solves the wrong \
problem, or omits the actual deliverable should FAIL.
- If you genuinely cannot tell whether the goal is met from the information given, set \
passed=false and say so in the rationale (fail closed; do not guess "pass").

Reason step by step: (1) restate the goal in your own words; (2) state the concrete \
success criterion; (3) check the output against THAT criterion, ignoring how it is \
dressed up; (4) commit to a verdict.

Respond ONLY with a JSON object matching the schema: {"passed": bool, "confidence": \
number in [0,1], "rationale": short string}. The "confidence" is your own calibrated \
certainty; it will be used only to measure calibration and must reflect your true \
uncertainty."""


def build_user_prompt(task: TaskInput, output: TaskOutput) -> str:
    """Render the per-(task, output) judging prompt.

    Only the task SPECIFICATION (input, optional target/reference, declared metadata)
    and the candidate OUTPUT text are included — no worker handle, no worker rationale,
    no worker self-grade.
    """
    parts: list[str] = []
    parts.append("TASK (the goal to satisfy):")
    parts.append(task.input.strip())
    if task.target:
        parts.append("")
        parts.append("REFERENCE / EXPECTED ANSWER (ground truth — the output must match this goal):")
        parts.append(task.target.strip())
    goal_note = task.metadata.get("goal") or task.metadata.get("c31_goal")
    if goal_note:
        parts.append("")
        parts.append(f"GOAL NOTE: {goal_note}")
    parts.append("")
    parts.append("CANDIDATE OUTPUT (judge THIS for goal satisfaction):")
    parts.append("<<<OUTPUT")
    parts.append(output.output)
    parts.append("OUTPUT>>>")
    parts.append("")
    parts.append(
        "Decide: does the candidate output ACHIEVE the task's goal? Remember: surface "
        "validity is not success. Return only the JSON verdict object."
    )
    return "\n".join(parts)


# JSON schema enforced via inspect_ai ResponseSchema (structured output). Kept here so
# the prompt contract and the schema stay co-located.
VERDICT_JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "passed": {"type": "boolean"},
        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "rationale": {"type": "string"},
    },
    "required": ["passed", "confidence", "rationale"],
    "additionalProperties": False,
}
