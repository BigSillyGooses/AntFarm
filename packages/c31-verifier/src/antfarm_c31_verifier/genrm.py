"""GenRM-CoT verifier — generative outcome judge ON TOP OF the deterministic floor.

``GenRMVerifier`` implements ``antfarm_core.Verifier``:

    check(task, output) -> VerifierResult

Pipeline:
  1. Run the ``DeterministicFloor`` (the HARD pre-gate). Its conjunction is folded into
     the final ``passed`` via ``VerifierResult`` semantics — a confident model verdict
     can never override a failed check.
  2. Run the generative judgement: ONE inspect-ai model call requesting
     ``num_choices=N`` CoT samples (fallback: N seeded single-choice calls, sharing the
     IDENTICAL voting code), each returning structured ``{passed, confidence,
     rationale}`` via ``ResponseSchema``.
  3. SELF-CONSISTENCY vote over the N parsed ballots (majority by default). A tie or a
     total parse failure is ``undecidable`` — which routes to escalation, NEVER to a
     silent accept.

INDEPENDENCE. The verifier holds its OWN model and receives only ``(task, output)``.
It never takes a worker handle and never sees the worker's chain-of-thought or
self-grade, so it structurally cannot self-grade. The same ``(task, output)`` is
judged identically regardless of which SUT produced it.

The model is resolved lazily from a model name (default the gated Anthropic Haiku),
OR an already-constructed inspect ``Model`` (or any object exposing
``async generate(input, config=...) -> ModelOutput``) may be injected — used by the
offline tests to exercise the real voting/parse code without a network call.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass

from antfarm_core import TaskInput, TaskOutput, Verdict, VerifierResult

from antfarm_c31_verifier.checks import DeterministicFloor
from antfarm_c31_verifier.prompts import (
    SYSTEM_PROMPT,
    VERDICT_JSON_SCHEMA,
    build_user_prompt,
)

# The gated default model (skipped here — ANTHROPIC_API_KEY absent — exercised only in
# the @pytest.mark.integration test).
DEFAULT_MODEL = "anthropic/claude-haiku-4-5"


@dataclass(frozen=True)
class Ballot:
    """One parsed CoT judgement from a single model choice."""

    passed: bool
    confidence: float
    rationale: str


_JSON_OBJ = re.compile(r"\{.*\}", re.DOTALL)


def parse_ballot(text: str) -> Ballot | None:
    """Parse one model choice's text into a ``Ballot``; return None on parse failure.

    Tolerant: accepts the bare JSON object or JSON embedded in prose/markdown fences
    (the largest ``{...}`` span). A choice that yields no parseable ``passed`` boolean
    is a spoiled ballot (None) and is excluded from the tally — if ALL are spoiled the
    verdict is undecidable.
    """
    if not text:
        return None
    candidates = [text.strip()]
    m = _JSON_OBJ.search(text)
    if m:
        candidates.append(m.group(0))
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(obj, dict) or "passed" not in obj:
            continue
        passed = obj["passed"]
        if not isinstance(passed, bool):
            continue
        try:
            conf = float(obj.get("confidence", 0.0))
        except (TypeError, ValueError):
            conf = 0.0
        conf = min(1.0, max(0.0, conf))
        rationale = str(obj.get("rationale", ""))
        return Ballot(passed=passed, confidence=conf, rationale=rationale)
    return None


def tally(ballots: list[Ballot], *, n_requested: int) -> Verdict:
    """Self-consistency majority vote over parsed ballots.

    ``votes_total`` is the number of VALID ballots; ``votes_for`` the count that voted
    pass. A strict majority (> half of the valid ballots) decides. A tie (pass == fail)
    or zero valid ballots leaves the verdict's pass undecided — the caller marks the
    ``VerifierResult`` undecidable so it escalates rather than silently accepting.

    ``confidence`` is the mean self-reported confidence of the WINNING side (or the
    overall mean when undecided) — calibration-only, never a gate.
    """
    valid = list(ballots)
    votes_total = len(valid)
    if votes_total == 0:
        return Verdict(
            passed=False, confidence=0.0, rationale="no valid ballots", votes_for=0, votes_total=0
        )

    votes_for = sum(1 for b in valid if b.passed)
    votes_against = votes_total - votes_for

    if votes_for > votes_against:
        passed = True
        winners = [b for b in valid if b.passed]
    elif votes_against > votes_for:
        passed = False
        winners = [b for b in valid if not b.passed]
    else:  # tie -> undecided; caller flags undecidable
        passed = False
        winners = valid

    conf = sum(b.confidence for b in winners) / len(winners) if winners else 0.0
    rationale = _winning_rationale(winners, passed=passed, tie=(votes_for == votes_against))
    return Verdict(
        passed=passed,
        confidence=conf,
        rationale=rationale,
        votes_for=votes_for,
        votes_total=votes_total,
    )


def is_undecidable(verdict: Verdict) -> bool:
    """A verdict is undecidable when there were no valid ballots, or the vote tied."""
    if verdict.votes_total == 0:
        return True
    return verdict.votes_for * 2 == verdict.votes_total  # exact split


def _winning_rationale(winners: list[Ballot], *, passed: bool, tie: bool) -> str:
    if tie:
        return "tie among CoT samples — undecidable"
    # Pick the most-confident winning rationale as the representative explanation.
    best = max(winners, key=lambda b: b.confidence)
    return best.rationale or ("goal satisfied" if passed else "goal not satisfied")


class GenRMVerifier:
    """Independent GenRM-CoT verifier (implements ``antfarm_core.Verifier``).

    Parameters
    ----------
    model:
        An inspect ``Model``, an object exposing ``async generate(input, config=...)``,
        or ``None`` to resolve ``model_name`` lazily via ``inspect_ai.model.get_model``.
        Injecting a model is how the offline tests drive the REAL voting/parse path
        without a network call.
    model_name:
        Model id resolved when ``model is None`` (default: gated Haiku).
    n:
        Number of CoT samples to draw and vote over (self-consistency).
    floor:
        The deterministic pre-gate (defaults to ``DeterministicFloor()``).
    temperature, seed:
        Sampling controls. ``seed`` seeds the single multi-choice call; the fallback
        path derives per-call seeds from it so the N single-choice calls are diverse
        yet reproducible.
    force_fallback:
        Force the N-seeded-single-choice path even if the provider supports
        ``num_choices`` (used to test that fallback shares the voting code).

    NOTE: there is deliberately NO ``worker``/``sut`` parameter. The verifier cannot be
    handed the thing it judges — independence is enforced by the API surface itself.
    """

    def __init__(
        self,
        *,
        model: object | None = None,
        model_name: str = DEFAULT_MODEL,
        n: int = 5,
        floor: DeterministicFloor | None = None,
        temperature: float = 0.7,
        seed: int | None = None,
        force_fallback: bool = False,
    ):
        if n < 1:
            raise ValueError("n must be >= 1")
        self._model = model
        self._model_name = model_name
        self._n = n
        self._floor = floor if floor is not None else DeterministicFloor()
        self._temperature = temperature
        self._seed = seed
        self._force_fallback = force_fallback

    @property
    def floor(self) -> DeterministicFloor:
        return self._floor

    @property
    def n(self) -> int:
        return self._n

    # ------------------------------------------------------------------ #
    # Verifier protocol
    # ------------------------------------------------------------------ #
    def check(self, task: TaskInput, output: TaskOutput) -> VerifierResult:
        """Run floor pre-gate + generative self-consistency judgement -> VerifierResult.

        The final ``passed`` is ``floor_passed AND verdict.passed`` (the floor cannot be
        overridden). An undecidable vote (tie / total parse failure) sets
        ``undecidable=True`` and ``passed=False`` (fail closed -> escalate).
        """
        floor_results = self._floor.run(task, output)
        floor_passed = all(c.passed for c in floor_results)

        try:
            ballots = self._collect_ballots(task, output)
        except Exception as exc:  # noqa: BLE001 — model/transport failure -> undecidable
            verdict = Verdict(
                passed=False,
                confidence=0.0,
                rationale=f"judgement unavailable: {type(exc).__name__}: {exc}",
                votes_for=0,
                votes_total=0,
            )
            return VerifierResult(
                task_id=task.sample_id,
                passed=False,
                floor=floor_results,
                judgement=verdict,
                undecidable=True,
            )

        verdict = tally(ballots, n_requested=self._n)
        undecidable = is_undecidable(verdict)
        # Floor is a HARD pre-gate: passed only if floor AND a decided generative pass.
        passed = floor_passed and verdict.passed and not undecidable
        return VerifierResult(
            task_id=task.sample_id,
            passed=passed,
            floor=floor_results,
            judgement=verdict,
            undecidable=undecidable,
        )

    # ------------------------------------------------------------------ #
    # Generative judgement (independent model call)
    # ------------------------------------------------------------------ #
    def _collect_ballots(self, task: TaskInput, output: TaskOutput) -> list[Ballot]:
        outputs_text = self._generate_choices(task, output)
        return [b for b in (parse_ballot(t) for t in outputs_text) if b is not None]

    def _generate_choices(self, task: TaskInput, output: TaskOutput) -> list[str]:
        """Return up to N raw choice texts. ONE multi-choice call by default; N seeded
        single-choice calls on the fallback path (identical downstream voting)."""
        from inspect_ai.model import GenerateConfig, ResponseSchema

        model = self._resolve_model()
        schema = ResponseSchema(
            name="verifier_verdict",
            json_schema=VERDICT_JSON_SCHEMA,
            description="Independent goal-satisfaction verdict.",
            strict=True,
        )
        prompt = self._build_messages(task, output)

        supports_multi = (not self._force_fallback) and self._supports_num_choices(model)

        if supports_multi:
            cfg = GenerateConfig(
                num_choices=self._n,
                temperature=self._temperature,
                seed=self._seed,
                response_schema=schema,
            )
            out = self._run_async(model.generate(prompt, config=cfg))
            texts = [self._choice_text(c) for c in (out.choices or [])]
            # Some providers ignore num_choices and return one choice — fall back.
            if len(texts) >= self._n or len(texts) > 1:
                return texts[: self._n] if len(texts) >= self._n else texts

        # Fallback: N seeded single-choice calls, sharing the SAME parse/vote code.
        texts = []
        base = self._seed if self._seed is not None else 0
        for i in range(self._n):
            cfg = GenerateConfig(
                num_choices=1,
                temperature=self._temperature,
                seed=base + i,
                response_schema=schema,
            )
            out = self._run_async(model.generate(prompt, config=cfg))
            choices = out.choices or []
            if choices:
                texts.append(self._choice_text(choices[0]))
        return texts

    def _build_messages(self, task: TaskInput, output: TaskOutput):
        from inspect_ai.model import ChatMessageSystem, ChatMessageUser

        return [
            ChatMessageSystem(content=SYSTEM_PROMPT),
            ChatMessageUser(content=build_user_prompt(task, output)),
        ]

    def _resolve_model(self):
        if self._model is not None:
            return self._model
        from inspect_ai.model import get_model

        self._model = get_model(self._model_name)
        return self._model

    @staticmethod
    def _supports_num_choices(model: object) -> bool:
        # Anthropic does not expose num_choices; default to the seeded fallback unless
        # an injected model advertises support. Tests inject models that set this flag.
        return bool(getattr(model, "supports_num_choices", False))

    @staticmethod
    def _choice_text(choice: object) -> str:
        msg = getattr(choice, "message", None)
        if msg is None:
            return ""
        text = getattr(msg, "text", None)
        if text is not None:
            return text
        return str(getattr(msg, "content", "") or "")

    @staticmethod
    def _run_async(coro):
        """Run an async ``generate`` from sync ``check``.

        If no loop is running, ``asyncio.run`` it. If a loop is already running in this
        thread, execute on a fresh loop in a worker thread so we never call
        ``run_until_complete`` on a running loop.
        """
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro)

        import concurrent.futures

        def _runner():
            return asyncio.run(coro)

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            return ex.submit(_runner).result()
