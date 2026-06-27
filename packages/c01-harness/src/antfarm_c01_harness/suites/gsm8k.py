"""GSM8K task suite — offline fixture + gated real loader.

Two halves:

1. **Offline embedded fixture** (``GSM8K_FIXTURE``): a handful of GSM8K-style word
   problems with known integer answers, plus a GSM8K-aware exact-match scorer that
   extracts the final number (honouring the ``#### answer`` convention and stripping
   ``$``/commas). Hermetic — no download, no model.

2. **Gated real loader** (``load_gsm8k_real``): pulls a slice of the actual GSM8K
   test set via ``inspect_evals`` (preferred) or the ``datasets`` HF package. This
   path downloads data and is only used by the integration repro, so callers must
   gate it behind ``@pytest.mark.integration``.
"""

from __future__ import annotations

import re

from antfarm_core import TaskInput
from inspect_ai.scorer import (
    CORRECT,
    INCORRECT,
    Score,
    Scorer,
    Target,
    accuracy,
    mean,
    scorer,
    stderr,
)
from inspect_ai.solver import TaskState

from antfarm_c01_harness.bridge import STORE_BRIDGE_ERROR

# --------------------------------------------------------------------------- #
# Numeric answer extraction (GSM8K convention)
# --------------------------------------------------------------------------- #

# The canonical GSM8K target format: rationale, then "#### <number>".
_HASH_ANSWER = re.compile(r"####\s*(.+?)\s*$", re.MULTILINE)
# A signed integer or decimal, possibly with thousands separators / $ signs.
_NUMBER = re.compile(r"-?\$?\s*\d[\d,]*(?:\.\d+)?")


def extract_gsm8k_answer(text: str | None) -> str | None:
    """Return the canonical numeric answer from a GSM8K-style string.

    Handles the ``#### answer`` suffix, ``$``/comma formatting, and falls back to
    the *last* number in the text (GSM8K answers are conventionally the final
    number a solver emits). Returns ``None`` when no number is present.
    """

    if not text:
        return None
    candidate = text
    hash_match = _HASH_ANSWER.search(text)
    if hash_match:
        candidate = hash_match.group(1)
    numbers = _NUMBER.findall(candidate)
    if not numbers:
        # No number after the #### marker; scan the whole text as a fallback.
        numbers = _NUMBER.findall(text)
    if not numbers:
        return None
    raw = numbers[-1]
    # The _NUMBER regex tolerates whitespace between a leading sign/`$` and the first
    # digit (e.g. "- 5"); strip ALL internal whitespace so the token parses as a number
    # (preserving its sign) instead of failing float() and falling back to the raw string,
    # which would mis-score an otherwise-correct answer.
    cleaned = "".join(raw.replace("$", "").replace(",", "").split())
    # Normalise integral decimals (e.g. "18.0" -> "18") so "18" == "18.0".
    try:
        f = float(cleaned)
        if f.is_integer():
            return str(int(f))
        return str(f)
    except ValueError:
        return cleaned


@scorer(metrics=[accuracy(), stderr(), mean()])
def gsm8k_scorer() -> Scorer:
    """Exact-match on the extracted final number (GSM8K convention)."""

    async def score(state: TaskState, target: Target) -> Score:
        bridge_error = state.store.get(STORE_BRIDGE_ERROR, None)
        predicted = extract_gsm8k_answer(state.output.completion if state.output else None)
        expected = extract_gsm8k_answer(target.text)
        passed = (
            bridge_error is None
            and predicted is not None
            and expected is not None
            and predicted == expected
        )
        return Score(
            value=CORRECT if passed else INCORRECT,
            answer=predicted if predicted is not None else "",
            explanation=bridge_error,
        )

    return score


# --------------------------------------------------------------------------- #
# Offline embedded fixture
# --------------------------------------------------------------------------- #

GSM8K_FIXTURE: list[TaskInput] = [
    TaskInput(
        sample_id="gsm8k-fixture-1",
        input=(
            "Natalia sold clips to 48 of her friends in April, and then she sold "
            "half as many clips in May. How many clips did she sell altogether in "
            "April and May?"
        ),
        target="Natalia sold 48/2 = 24 clips in May.\nAltogether 48 + 24 = 72.\n#### 72",
        metadata={"source": "gsm8k-style"},
    ),
    TaskInput(
        sample_id="gsm8k-fixture-2",
        input=(
            "Weng earns $12 an hour for babysitting. Yesterday, she just did 50 "
            "minutes of babysitting. How much did she earn?"
        ),
        target="50/60 * 12 = 10 dollars.\n#### 10",
        metadata={"source": "gsm8k-style"},
    ),
    TaskInput(
        sample_id="gsm8k-fixture-3",
        input=(
            "Betty is saving money for a new wallet which costs $100. Betty has "
            "only half of the money she needs. Her parents decided to give her $15 "
            "for that purpose, and her grandparents twice as much as her parents. "
            "How much more money does Betty need to buy the wallet?"
        ),
        target="Betty has 50. Grandparents give 30. 50+15+30 = 95. 100-95 = 5.\n#### 5",
        metadata={"source": "gsm8k-style"},
    ),
    TaskInput(
        sample_id="gsm8k-fixture-4",
        input=(
            "James writes a 3-page letter to 2 different friends twice a week. How "
            "many pages does he write a year?"
        ),
        target="3*2 = 6 pages per time. 6*2 = 12 per week. 12*52 = 624.\n#### 624",
        metadata={"source": "gsm8k-style"},
    ),
    TaskInput(
        sample_id="gsm8k-fixture-5",
        input=(
            "A robe takes 2 bolts of blue fiber and half that much white fiber. How "
            "many bolts in total does it take?"
        ),
        target="2 blue + 1 white = 3 bolts.\n#### 3",
        metadata={"source": "gsm8k-style"},
    ),
]

# Map of sample_id -> canonical numeric answer, handy for building stub SUTs in tests.
GSM8K_FIXTURE_ANSWERS: dict[str, str] = {
    t.sample_id: extract_gsm8k_answer(t.target) or "" for t in GSM8K_FIXTURE
}


# --------------------------------------------------------------------------- #
# Gated real loader (integration only — downloads data / calls a model)
# --------------------------------------------------------------------------- #

GSM8K_PROMPT_TEMPLATE = (
    "Solve the following grade-school math problem. Think step by step, then give "
    "the final numeric answer on its own line prefixed with '#### '.\n\n{question}"
)


def load_gsm8k_real(limit: int = 50, split: str = "test") -> list[TaskInput]:
    """Load a slice of the REAL GSM8K dataset as ``TaskInput`` rows.

    Tries ``inspect_evals.gsm8k`` first (it owns the canonical record->Sample
    mapping); falls back to the HuggingFace ``datasets`` package. NETWORK: downloads
    the dataset — integration use only. Raises ``RuntimeError`` if neither source is
    available so the gated test can xfail/skip with a clear message.
    """

    # Preferred: HuggingFace datasets (stable, no extra inspect_evals dep needed).
    try:
        from datasets import load_dataset  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - integration path
        raise RuntimeError(
            "Real GSM8K load requires the 'datasets' package (HF). Install it to run "
            "the integration repro."
        ) from exc

    ds = load_dataset("gsm8k", "main", split=split)  # pragma: no cover - integration
    rows: list[TaskInput] = []  # pragma: no cover - integration
    for i, row in enumerate(ds):  # pragma: no cover - integration
        if i >= limit:
            break
        rows.append(
            TaskInput(
                sample_id=f"gsm8k-real-{split}-{i}",
                input=GSM8K_PROMPT_TEMPLATE.format(question=row["question"]),
                target=row["answer"],
                metadata={"source": "gsm8k", "split": split, "index": i},
            )
        )
    return rows  # pragma: no cover - integration


# Published GSM8K accuracy reference points (used by the integration tolerance band).
# Documented so the integration assertion has a defensible target. These are
# approximate published figures for capable instruction-tuned models.
GSM8K_PUBLISHED_REFERENCE: dict[str, float] = {
    # Anthropic Claude Haiku class models report high-80s to low-90s on GSM8K.
    "anthropic/claude-haiku-4-5": 0.88,
}
