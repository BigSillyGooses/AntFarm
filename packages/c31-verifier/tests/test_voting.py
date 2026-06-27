"""Self-consistency voting + ballot parsing (the code shared by both model paths)."""

from __future__ import annotations

from antfarm_c31_verifier import Ballot, is_undecidable, parse_ballot, tally

from .conftest import verdict_json


def _b(passed: bool, conf: float = 0.8) -> Ballot:
    return Ballot(passed=passed, confidence=conf, rationale="r")


def test_parse_ballot_bare_and_embedded_json():
    assert parse_ballot(verdict_json(True, 0.9, "ok")) == Ballot(True, 0.9, "ok")
    # embedded in markdown / prose
    fenced = "Here is my verdict:\n```json\n" + verdict_json(False, 0.3, "no") + "\n```"
    assert parse_ballot(fenced) == Ballot(False, 0.3, "no")


def test_parse_ballot_spoiled():
    assert parse_ballot("") is None
    assert parse_ballot("not json at all") is None
    assert parse_ballot('{"confidence": 0.9}') is None  # missing passed
    assert parse_ballot('{"passed": "yes"}') is None  # passed not a bool
    # confidence clamped, non-numeric -> 0
    b = parse_ballot('{"passed": true, "confidence": "high", "rationale": "x"}')
    assert b is not None and b.confidence == 0.0


def test_three_of_five_majority_passes():
    ballots = [_b(True), _b(True), _b(True), _b(False), _b(False)]
    v = tally(ballots, n_requested=5)
    assert v.passed
    assert v.votes_for == 3 and v.votes_total == 5
    assert not is_undecidable(v)


def test_three_of_five_majority_fails():
    ballots = [_b(False), _b(False), _b(False), _b(True), _b(True)]
    v = tally(ballots, n_requested=5)
    assert not v.passed
    assert v.votes_for == 2 and v.votes_total == 5
    assert not is_undecidable(v)


def test_tie_is_undecidable():
    ballots = [_b(True), _b(True), _b(False), _b(False)]
    v = tally(ballots, n_requested=4)
    assert v.votes_for == 2 and v.votes_total == 4
    assert is_undecidable(v)


def test_all_spoiled_is_undecidable():
    v = tally([], n_requested=5)
    assert v.votes_total == 0
    assert is_undecidable(v)


def test_confidence_is_winning_side_mean_only():
    # winners are the 2 pass ballots; confidence reflects them, not the losers.
    ballots = [_b(True, 0.6), _b(True, 0.8), _b(False, 0.99)]
    v = tally(ballots, n_requested=3)
    assert v.passed
    assert abs(v.confidence - 0.7) < 1e-9
