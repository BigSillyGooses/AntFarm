"""Shared test rigs for C2.1.

These are IN-TEST rigs only (stub PolicyEngine / no-op governor / EmergencyStop stub) —
the broker + registry under test are the real thing, and the ControlPlane they route
through is the REAL assembled Phase-1 plane wired to a real C1.3 DurableExecutor and a
real C0.2 SqliteAuditLog. The only stubs are the policy verdict source and the governor,
which is exactly the seam this work unit is allowed to mock.
"""

from __future__ import annotations

from antfarm_core import (
    ActionRequest,
    ConsumptionSample,
    Decision,
    GovernorVerdict,
    PolicyDecision,
    StopVerdict,
)


class StubPolicyEngine:
    """A PolicyEngine that returns a verdict per a {action -> Decision} matrix.

    Default (unmatched) is DENY — deny-by-default, the blueprint's posture. A single
    default override is allowed so an "allow everything" rig is one line.
    """

    def __init__(
        self,
        matrix: dict[str, Decision] | None = None,
        default: Decision = Decision.DENY,
    ) -> None:
        self.matrix = matrix or {}
        self.default = default
        self.calls: list[ActionRequest] = []

    def authorize(self, request: ActionRequest) -> PolicyDecision:
        self.calls.append(request)
        decision = self.matrix.get(request.action, self.default)
        return PolicyDecision(
            decision=decision,
            reason=f"stub:{decision.value}",
            matched_policies=[f"stub::{request.action}"],
            fail_closed=False,
        )


class NoopGovernor:
    """A governor that never trips. Accepts the optional action/resource kwargs the
    real ControlPlane passes for runaway-signature accounting."""

    def __init__(self) -> None:
        self.samples: list[ConsumptionSample] = []

    def observe(
        self,
        sample: ConsumptionSample,
        action: str | None = None,
        resource: str | None = None,
    ) -> GovernorVerdict:
        self.samples.append(sample)
        return GovernorVerdict(verdict=StopVerdict.CONTINUE)


class StubEmergencyStop:
    """An EmergencyStop stub: advisory tripped()/trip(). Starts untripped."""

    def __init__(self) -> None:
        self._tripped = False
        self.trips: list[str] = []

    def tripped(self) -> bool:
        return self._tripped

    def trip(self, reason: str) -> None:
        self._tripped = True
        self.trips.append(reason)


class Counter:
    """A side-effect counter so a test can assert an effect ran exactly N times."""

    def __init__(self) -> None:
        self.n = 0

    def bump(self, **kwargs) -> str:
        self.n += 1
        return f"ran#{self.n}"
