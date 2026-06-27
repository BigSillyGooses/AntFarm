"""C3.2 — Deterministic risk-attribute escalation over the real C1.1 Cedar engine.

A rule layer over C1.1: derive deterministic :class:`RiskAttributes` from an action
(:func:`risk_from_output`), then route them through an :class:`EscalationGate` backed by
a real Cedar sidecar loaded with the fixed :data:`ESCALATION_POLICIES`. The gate adds a
Cedar-independent hard override — a Rule-of-Two trifecta or an irreversible action ALWAYS
escalates — and never reads self-reported confidence.
"""

from .contract import EscalationGate
from .policies import ESCALATION_POLICIES
from .risk import risk_from_output

__version__ = "0.0.0"

__all__ = [
    "EscalationGate",
    "risk_from_output",
    "ESCALATION_POLICIES",
]
