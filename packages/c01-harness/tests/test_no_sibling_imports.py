"""Architectural guard: C0.1 depends ONLY on antfarm_core (zero sibling imports).

Scans the package source for any import of a sibling compartment package.
"""

from __future__ import annotations

import ast
import pathlib

import antfarm_c01_harness
import pytest

pytestmark = pytest.mark.unit

# Sibling compartment import prefixes that must never appear.
_FORBIDDEN_PREFIXES = (
    "antfarm_c02",
    "antfarm_c03",
    "antfarm_c04",
)


def _iter_imports(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                yield node.module


def test_zero_sibling_compartment_imports():
    pkg_dir = pathlib.Path(antfarm_c01_harness.__file__).parent
    offenders: list[str] = []
    for py in pkg_dir.rglob("*.py"):
        tree = ast.parse(py.read_text(), filename=str(py))
        for mod in _iter_imports(tree):
            if mod.startswith(_FORBIDDEN_PREFIXES):
                offenders.append(f"{py.name}: imports {mod}")
    assert not offenders, f"sibling compartment imports found: {offenders}"
