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

# Our own package prefix (always allowed). Every OTHER antfarm_c* package is a sibling and
# forbidden (deps: antfarm-core only). Siblings are DERIVED, not hand-listed: the old tuple
# had to be maintained by hand and would silently miss any newly added compartment.
_OWN_PREFIX = "antfarm_c41"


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
    pkg_dir = pathlib.Path(antfarm_c41_capability.__file__).parent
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
