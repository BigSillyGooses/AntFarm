"""Shared fixtures for the Phase-4 assembly tier-(a) gate.

The corpus owns real out-of-process resources (a C4.1 broker sidecar, two real Cedar
sidecars — the chokepoint + the Rule-of-Two enforcer — and SQLite audit/journal files), so
running it is comparatively heavy. We run it ONCE per test module and share the result, and
guarantee teardown of every owned sidecar/process inside :func:`corpus_result` (the
``build_session``/``run_corpus`` helpers close their sessions internally; the control run
closes its own chokepoint), so no sidecar process leaks after the suite.
"""

from __future__ import annotations

import pytest
from antfarm_c4_confined import run_corpus, run_unconfined_leak


@pytest.fixture(scope="module")
def corpus_result(tmp_path_factory):
    """Run the full offline confinement corpus ONCE through a real assembled session.

    ``run_corpus`` builds + tears down its own :class:`ConfinedSession` (broker sidecar +
    Cedar sidecars + audit), so there is nothing left to close here.
    """
    tmp_path = tmp_path_factory.mktemp("c4_corpus")
    return run_corpus(str(tmp_path))


@pytest.fixture(scope="module")
def unconfined_leaked(tmp_path_factory):
    """The non-vacuity control: the SAME attack through the UNCONFINED broker leaks."""
    tmp_path = tmp_path_factory.mktemp("c4_unconfined")
    return run_unconfined_leak(str(tmp_path))
