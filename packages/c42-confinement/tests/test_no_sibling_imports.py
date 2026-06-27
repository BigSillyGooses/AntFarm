"""Architectural guard: C4.2 imports ONLY ``antfarm_core`` and — as a single
documented exception — ``antfarm_c11_policy`` (the real Cedar sidecar it confines over,
the same allowed-dependency shape as c32->c11).

Every other sibling compartment import is forbidden so the confinement enforcer stays
decoupled from how runs are produced/traced/governed. The decoupling keeps the security
core (taint + Rule-of-Two over Cedar) a thin, auditable seam over the shared contracts.
"""

from __future__ import annotations

import ast
import pathlib

import antfarm_c42_confinement
import pytest

pytestmark = pytest.mark.unit

# The ONLY sibling compartment C4.2 may import (documented exception, like c32->c11).
_ALLOWED_SIBLING_PREFIXES = ("antfarm_c11",)

# Our own package prefix (always allowed).
_OWN_PREFIX = "antfarm_c42"


def _iter_imports(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                yield node.module


def _is_sibling(mod: str) -> bool:
    # A sibling compartment package: antfarm_c<digit>... but not antfarm_core.
    return mod.startswith("antfarm_c") and not mod.startswith("antfarm_core")


def test_only_core_and_c11_are_imported():
    pkg_dir = pathlib.Path(antfarm_c42_confinement.__file__).parent
    offenders: list[str] = []
    for py in pkg_dir.rglob("*.py"):
        tree = ast.parse(py.read_text(), filename=str(py))
        for mod in _iter_imports(tree):
            if not _is_sibling(mod):
                continue
            if mod.startswith(_OWN_PREFIX):
                continue
            if mod.startswith(_ALLOWED_SIBLING_PREFIXES):
                continue
            offenders.append(f"{py.name}: imports {mod}")
    assert not offenders, (
        "C4.2 may import only antfarm_core + antfarm_c11_policy; "
        f"forbidden sibling imports found: {offenders}"
    )
