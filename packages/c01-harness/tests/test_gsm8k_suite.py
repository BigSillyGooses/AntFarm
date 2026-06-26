"""Unit tests for the GSM8K offline fixture and numeric answer extraction."""

from __future__ import annotations

import pytest
from antfarm_c01_harness import GSM8K_FIXTURE, GSM8K_FIXTURE_ANSWERS, extract_gsm8k_answer
from antfarm_c01_harness.suites import registered_suite_names, resolve_suite

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "text,expected",
    [
        ("The answer is 72.\n#### 72", "72"),
        ("blah\n#### 1,024", "1024"),
        ("cost is $10", "10"),
        ("#### $1,234.00", "1234"),
        ("the result rounds to 18.0", "18"),
        ("She walked 3.5 miles", "3.5"),
        ("first 5 then 12 then finally 42", "42"),
        ("temperature dropped to -7 degrees", "-7"),
        ("no numbers here", None),
        ("", None),
        (None, None),
    ],
)
def test_extract_gsm8k_answer(text, expected):
    assert extract_gsm8k_answer(text) == expected


def test_fixture_has_five_samples_with_known_answers():
    assert len(GSM8K_FIXTURE) == 5
    assert GSM8K_FIXTURE_ANSWERS == {
        "gsm8k-fixture-1": "72",
        "gsm8k-fixture-2": "10",
        "gsm8k-fixture-3": "5",
        "gsm8k-fixture-4": "624",
        "gsm8k-fixture-5": "3",
    }


def test_registry_resolves_fixture_suite():
    assert "gsm8k-fixture" in registered_suite_names()
    samples, scorer_factory = resolve_suite("gsm8k-fixture")
    assert len(samples) == 5
    # scorer_factory is an Inspect scorer constructor (callable).
    assert callable(scorer_factory)


def test_resolve_unknown_suite_raises():
    with pytest.raises(KeyError):
        resolve_suite("does-not-exist")
