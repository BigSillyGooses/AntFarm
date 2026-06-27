"""Architectural guard: C0.3 depends ONLY on antfarm_core (zero sibling imports).

Scans the package source for any import of a sibling compartment package. The
scoring ledger must stay decoupled from how runs are produced (C0.1) or traced
(C0.2) — it consumes only the shared ``antfarm_core`` contracts.
"""

from __future__ import annotations

import ast
import pathlib

import antfarm_c03_ledger
import pytest

pytestmark = pytest.mark.unit

# Our own package prefix (always allowed). Siblings are DERIVED, not hand-listed: a
# hardcoded list silently goes stale as compartments are added (the old list named
# prefixes that match none of the real sibling package names, so the guard caught nothing).
_OWN_PREFIX = "antfarm_c03"


def _is_sibling(mod: str) -> bool:
    # A sibling compartment package: antfarm_c<...> but not the shared antfarm_core.
    return mod.startswith("antfarm_c") and not mod.startswith("antfarm_core")


def _iter_imports(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                yield node.module


def test_zero_sibling_compartment_imports():
    pkg_dir = pathlib.Path(antfarm_c03_ledger.__file__).parent
    offenders: list[str] = []
    for py in pkg_dir.rglob("*.py"):
        tree = ast.parse(py.read_text(), filename=str(py))
        for mod in _iter_imports(tree):
            if not _is_sibling(mod):
                continue
            if mod.startswith(_OWN_PREFIX):
                continue
            offenders.append(f"{py.name}: imports {mod}")
    assert not offenders, f"sibling compartment imports found: {offenders}"
