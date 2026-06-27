"""Make the local ``sandbox_workers`` helper importable under importlib mode, and
register the ``integration`` marker (excluded from the default offline run)."""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "integration: slower OS-level sandbox checks (excluded by default)"
    )


def pytest_collection_modifyitems(config, items):
    # Mirror the repo convention: `integration` excluded unless explicitly selected.
    if config.getoption("-m"):
        return
    skip = pytest.mark.skip(reason="integration excluded by default (-m integration to run)")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)
