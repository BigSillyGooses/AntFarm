"""Regression: governor.observe must be dispatched by SIGNATURE introspection, not by
calling it and catching TypeError.

A bare ``except TypeError`` around ``observe(sample, action=, resource=)`` could not tell an
argument-binding error from a TypeError raised INSIDE observe's body — so a real governor
bug was masked AND the proposal was observed a SECOND time (double-folding runaway counters
/ heartbeats). The plane now inspects the signature and calls observe exactly once.
"""

from __future__ import annotations

import pytest
from antfarm_c1_control_plane import ControlPlane
from antfarm_core import ActionRequest, ConsumptionSample

pytestmark = pytest.mark.unit

_SENTINEL = object()


def _plane(governor) -> ControlPlane:
    # Only the governor is exercised by _observe; the other collaborators are unused here.
    return ControlPlane(policy=None, governor=governor, stop=None, durable=None, audit=None)


def _sample() -> ConsumptionSample:
    return ConsumptionSample(request_id="r1", iterations=1)


def _request() -> ActionRequest:
    return ActionRequest(request_id="r1", principal="w", action="act", resource="res")


class _GovWithKwargs:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def observe(self, sample, action=None, resource=None):
        self.calls.append((action, resource))
        return _SENTINEL


class _GovMinimal:
    def __init__(self) -> None:
        self.calls = 0

    def observe(self, sample):
        self.calls += 1
        return _SENTINEL


class _GovRaisesInBody:
    def __init__(self) -> None:
        self.calls = 0

    def observe(self, sample, action=None, resource=None):
        self.calls += 1
        raise TypeError("bug deep inside observe()")


def test_full_governor_observed_once_with_kwargs():
    gov = _GovWithKwargs()
    out = _plane(gov)._observe(_sample(), _request())
    assert out is _SENTINEL
    assert gov.calls == [("act", "res")]  # called exactly once, with the kwargs


def test_minimal_governor_observed_once_without_kwargs():
    gov = _GovMinimal()
    out = _plane(gov)._observe(_sample(), _request())
    assert out is _SENTINEL
    assert gov.calls == 1


def test_typeerror_in_observe_body_propagates_and_is_not_double_called():
    gov = _GovRaisesInBody()
    with pytest.raises(TypeError):
        _plane(gov)._observe(_sample(), _request())
    assert gov.calls == 1  # NOT masked into a second observe(sample) call
