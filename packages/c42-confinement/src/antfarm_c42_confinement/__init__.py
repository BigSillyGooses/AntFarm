"""C4.2 — provenance taint + Rule-of-Two STRUCTURAL confinement enforcer.

Architectural, deterministic confinement over the real C1.1 Cedar engine — NOT
detection. Two structural invariants:

* Provenance is session-scoped, parent-persisted, and FAIL-CLOSED (unknown -> tainted);
  ids are broker-assigned and write-once so an agent cannot forge a trusted label
  (:class:`DictTaintTracker`).
* A tainted Rule-of-Two trifecta (cumulative-taint untrusted_input + sensitive_access +
  external_state_change) routes to a HUMAN_GATE — block the autonomous path AND escalate,
  never a silent DENY — via a Cedar-independent hard override plus a real Cedar policy set
  (:class:`RuleOfTwoEnforcerCedar`, :data:`CONFINEMENT_POLICIES`).

Sanitization (:mod:`.sanitize`) is a documented SECONDARY layer only; the safety
guarantee does not depend on it.
"""

from .contract import RuleOfTwoEnforcerCedar
from .policies import (
    CONFINEMENT_AUTH,
    CONFINEMENT_ESCALATION,
    CONFINEMENT_POLICIES,
)
from .sanitize import CommandSans, strip_struq_delimiters
from .tracker import DictTaintTracker

__version__ = "0.0.0"

__all__ = [
    "DictTaintTracker",
    "RuleOfTwoEnforcerCedar",
    "CONFINEMENT_POLICIES",
    "CONFINEMENT_AUTH",
    "CONFINEMENT_ESCALATION",
    "strip_struq_delimiters",
    "CommandSans",
]
