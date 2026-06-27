"""Regression: GSM8K answer extraction must not mis-score a number with a spaced sign.

The _NUMBER regex tolerates whitespace between a leading sign/`$` and the first digit, so
"- 5" was captured whole; float() then failed on the internal space and the raw string was
returned, mis-scoring an otherwise-correct answer. Cleaning now strips internal whitespace
so the token parses (preserving its sign).
"""

from __future__ import annotations

import pytest
from antfarm_c01_harness.suites.gsm8k import extract_gsm8k_answer

pytestmark = pytest.mark.unit


def test_spaced_negative_sign_is_parsed_preserving_sign():
    assert extract_gsm8k_answer("the net change is - 5") == "-5"


def test_spaced_dollar_sign_is_parsed():
    assert extract_gsm8k_answer("that costs $ 12") == "12"


def test_hash_answer_convention_still_works():
    assert extract_gsm8k_answer("blah\n#### 72") == "72"


def test_integral_decimal_normalized():
    assert extract_gsm8k_answer("answer: 18.0") == "18"


def test_no_number_returns_none():
    assert extract_gsm8k_answer("no digits here") is None
