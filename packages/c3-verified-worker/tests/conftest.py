"""Shared fixtures for the Phase-3 VerifiedWorker assembly tests."""

from __future__ import annotations

import os

import pytest


@pytest.fixture
def have_anthropic_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))
