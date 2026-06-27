"""Architectural guard: C4.1 depends ONLY on antfarm_core (zero sibling imports).

Scans the package source for any import of a *sibling* compartment package. The
capability broker must stay decoupled — it consumes only the shared ``antfarm_core``
contracts and signs/verifies tokens in isolation. Audit, taint, and the Cedar engine are
assembly concerns wired in by the C4.x integrator, never imported here. This is the
``security`` property "the broker is a self-contained, out-of-process signer": no sibling
can smuggle the key or the policy in or out.
"""

from __future__ import annotations

import ast
import pathlib

import antfarm_c41_capability
import pytest

pytestmark = pytest.mark.unit

# Every compartment basename other than our own. An import of any of these from the C4.1
# source is a decoupling violation (deps: antfarm-core only).
_FORBIDDEN_PREFIXES = (
    "antfarm_c01",
    "antfarm_c02",
    "antfarm_c03",
    "antfarm_c11",
    "antfarm_c12",
    "antfarm_c13",
    "antfarm_c21",
    "antfarm_c22",
    "antfarm_c23",
    "antfarm_c31",
    "antfarm_c32",
    "antfarm_c42",
    "antfarm_c4_confined",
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
    pkg_dir = pathlib.Path(antfarm_c41_capability.__file__).parent
    offenders: list[str] = []
    for py in pkg_dir.rglob("*.py"):
        tree = ast.parse(py.read_text(), filename=str(py))
        for mod in _iter_imports(tree):
            if mod.startswith(_FORBIDDEN_PREFIXES):
                offenders.append(f"{py.name}: imports {mod}")
    assert not offenders, f"sibling compartment imports found: {offenders}"
