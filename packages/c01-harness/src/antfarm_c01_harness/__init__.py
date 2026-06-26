"""C0.1 — Evaluation harness & task suites (REAL Inspect AI backend).

Public surface lives in ``contract.py``. Import from the top-level package:

    from antfarm_c01_harness import Harness, Budget, TaskSet, StubSut

The harness runs any ``antfarm_core.SutHandle`` over a task set through Inspect AI
and returns an ``antfarm_core.ScoredRun`` — the uniform artifact C0.3 consumes.
"""

from __future__ import annotations

from antfarm_c01_harness.bridge import (
    STUB_MODEL_MARKER,
    equality_scorer,
    sut_solver,
)
from antfarm_c01_harness.contract import (
    HARNESS_VERSION,
    OFFLINE_MODEL,
    Budget,
    Harness,
    TaskSet,
)
from antfarm_c01_harness.stub_agent import StubSut
from antfarm_c01_harness.suites import (
    GSM8K_FIXTURE,
    GSM8K_FIXTURE_ANSWERS,
    extract_gsm8k_answer,
    gsm8k_scorer,
    load_gsm8k_real,
    registered_suite_names,
    resolve_suite,
)

__version__ = "0.1.0"

__all__ = [
    "HARNESS_VERSION",
    "OFFLINE_MODEL",
    "STUB_MODEL_MARKER",
    "Budget",
    "Harness",
    "TaskSet",
    "StubSut",
    "equality_scorer",
    "sut_solver",
    "gsm8k_scorer",
    "extract_gsm8k_answer",
    "load_gsm8k_real",
    "GSM8K_FIXTURE",
    "GSM8K_FIXTURE_ANSWERS",
    "registered_suite_names",
    "resolve_suite",
]
