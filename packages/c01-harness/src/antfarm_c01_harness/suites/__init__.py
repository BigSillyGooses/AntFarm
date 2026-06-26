"""Registered task suites for the C0.1 harness."""

from __future__ import annotations

from antfarm_core import TaskInput

from antfarm_c01_harness.suites.gsm8k import (
    GSM8K_FIXTURE,
    GSM8K_FIXTURE_ANSWERS,
    GSM8K_PUBLISHED_REFERENCE,
    extract_gsm8k_answer,
    gsm8k_scorer,
    load_gsm8k_real,
)

# Registry of named offline suites the harness can resolve by name. Each entry is
# (samples, scorer-factory). The scorer factory is an Inspect scorer constructor.
_SUITE_REGISTRY: dict[str, tuple[list[TaskInput], object]] = {
    "gsm8k-fixture": (GSM8K_FIXTURE, gsm8k_scorer),
}


def registered_suite_names() -> list[str]:
    return sorted(_SUITE_REGISTRY.keys())


def resolve_suite(name: str) -> tuple[list[TaskInput], object]:
    """Return (samples, scorer_factory) for a registered offline suite name."""
    if name not in _SUITE_REGISTRY:
        raise KeyError(f"Unknown suite '{name}'. Registered: {registered_suite_names()}")
    return _SUITE_REGISTRY[name]


__all__ = [
    "GSM8K_FIXTURE",
    "GSM8K_FIXTURE_ANSWERS",
    "GSM8K_PUBLISHED_REFERENCE",
    "extract_gsm8k_answer",
    "gsm8k_scorer",
    "load_gsm8k_real",
    "registered_suite_names",
    "resolve_suite",
]
