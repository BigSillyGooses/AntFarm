"""Architectural guard: c4-confined is the ONLY Phase-4 package allowed to import the
compartments — and it imports ONLY ``antfarm_core`` plus the explicitly-composed
compartments (the assembly seam), nothing else.

This is the dual of the compartments' own no-sibling-imports tests: a compartment may
import only ``antfarm_core`` (+ a documented exception); the INTEGRATOR is where the
compartments are wired together. We pin the exact allowed set so an accidental dependency
on an unrelated package (or a yet-unbuilt phase) is caught.
"""

from __future__ import annotations

import ast
import pathlib

import antfarm_c4_confined
import pytest

pytestmark = pytest.mark.unit

# Our own package prefix (always allowed).
_OWN_PREFIX = "antfarm_c4_confined"

# The exact compartments the Phase-4 assembly is permitted to compose. Everything the
# confined flow wires: the control-plane chokepoint + its policy/durable pieces, the typed
# tool layer, the Phase-2 worker, the C4.x security compartments, and the C0.x harness/
# spine/ledger. A sibling import OUTSIDE this set fails the guard.
_ALLOWED_SIBLING_PREFIXES = (
    "antfarm_c1_control_plane",
    "antfarm_c11_policy",
    "antfarm_c13_durable",
    "antfarm_c21_tools",
    "antfarm_c2_worker",
    "antfarm_c41_capability",
    "antfarm_c42_confinement",
    "antfarm_c01_harness",
    "antfarm_c02_spine",
    "antfarm_c03_ledger",
)


def _iter_imports(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                yield node.module


def _is_sibling(mod: str) -> bool:
    # A sibling compartment package: antfarm_c<...> but not antfarm_core.
    return mod.startswith("antfarm_c") and not mod.startswith("antfarm_core")


def test_only_core_and_composed_compartments_are_imported():
    pkg_dir = pathlib.Path(antfarm_c4_confined.__file__).parent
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
        "c4-confined may import only antfarm_core + the explicitly-composed compartments; "
        f"unexpected sibling imports found: {offenders}"
    )
