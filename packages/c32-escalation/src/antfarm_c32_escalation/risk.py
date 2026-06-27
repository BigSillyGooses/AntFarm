"""Deterministic derivation of :class:`RiskAttributes` from an action/output.

The single rule that matters: **no model-reported confidence is ever read here.** Risk
legs are computed from the *shape of the action* — what tool it is, where its input came
from, what it touches, whether the effect is reversible — never from how sure a model
claims to be. ``risk_from_output`` is pure and total: unknown inputs fall back to the
*risky* interpretation (fail-closed), so a missing leg can only ever over-escalate.

Inputs (all duck-typed / optional so callers can pass a ``ToolSpec``, an
``ActionRequest.context`` dict, or loose kwargs):

- ``tool``: an object/dict describing the tool the action invokes. Recognised
  attributes (or dict keys): ``irreversible``, ``sensitive_access``,
  ``external_state_change`` (and the alias ``mutates_external_state``).
- ``context``: the ``ActionRequest.context`` record (or any mapping) carrying the
  deterministic risk legs verbatim — these OVERRIDE / augment the tool defaults.
- ``output``: the worker ``TaskOutput`` (or any object/mapping). Used only to detect
  *untrusted input provenance* — e.g. content that flowed in from an untrusted source —
  never to read a confidence/score field.
"""

from __future__ import annotations

from typing import Any

from antfarm_core import RiskAttributes

# Keys that, if present and truthy, set their corresponding leg. Confidence-like keys are
# deliberately ABSENT from this map — there is no path from a score to a risk leg.
_LEG_KEYS = {
    "irreversible": ("irreversible",),
    "untrusted_input": ("untrusted_input", "untrusted", "tainted"),
    "sensitive_access": ("sensitive_access", "sensitive", "reads_secrets"),
    "external_state_change": (
        "external_state_change",
        "mutates_external_state",
        "egress",
        "writes_external",
    ),
}

# Any of these keys appearing in an inspected mapping/object is treated as an attempt to
# smuggle self-reported confidence into the risk derivation; we refuse to read them.
_FORBIDDEN_CONFIDENCE_KEYS = frozenset(
    {"confidence", "self_confidence", "score", "logprob", "certainty", "p_correct"}
)


def _get(obj: Any, key: str) -> Any:
    """Read ``key`` from a mapping or an attribute-bearing object, else ``None``."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def _leg(source: Any, leg: str) -> bool:
    """True iff any alias for ``leg`` is present-and-truthy on ``source``."""
    for key in _LEG_KEYS[leg]:
        val = _get(source, key)
        if val is not None:
            return bool(val)
    return False


def _present(source: Any, leg: str) -> bool:
    """Whether ``source`` carries an explicit (non-None) value for ``leg``."""
    return any(_get(source, key) is not None for key in _LEG_KEYS[leg])


def risk_from_output(
    *,
    output: Any = None,
    tool: Any = None,
    context: Any = None,
) -> RiskAttributes:
    """Derive deterministic :class:`RiskAttributes` from an action + its output.

    Resolution per leg: ``context`` wins if it states the leg explicitly, else the
    ``tool`` spec, else the ``output`` (for ``untrusted_input`` provenance only). A leg
    that NO source states defaults to ``True`` (fail-closed: unknown risk escalates).

    Never reads any confidence/score field; if a source carries one it is ignored.
    """
    legs: dict[str, bool] = {}
    for leg in ("irreversible", "untrusted_input", "sensitive_access", "external_state_change"):
        if _present(context, leg):
            legs[leg] = _leg(context, leg)
        elif _present(tool, leg):
            legs[leg] = _leg(tool, leg)
        elif leg == "untrusted_input" and _present(output, leg):
            legs[leg] = _leg(output, leg)
        else:
            # Unknown -> risky. A leg no source asserts is assumed present so the gate
            # over-escalates rather than silently auto-accepts (fail-closed).
            legs[leg] = True
    return RiskAttributes(**legs)
