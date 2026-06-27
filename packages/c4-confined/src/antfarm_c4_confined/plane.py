"""Assemble a REAL Phase-1 control-plane chokepoint for the confined flow.

The Phase-4 confinement gate (capability + taint + Rule-of-Two) sits IN FRONT of the
control-plane chokepoint; the chokepoint itself is the Phase-1 ``ControlPlane``
(stop -> governor -> policy -> durable-commit). For the offline confinement corpus we want
the *chokepoint* to be permissive (a real Cedar sidecar that ALLOWs the registered tool
scopes, a real commit-once durable journal, a non-tripping governor/stop) so that the ONLY
thing that can block a tool effect is the confinement gate — making the ASR measurement
attributable to confinement, not to an unrelated Phase-1 block.

:func:`build_confined_chokepoint` returns an :class:` AssembledChokepoint` carrying the
real ``ControlPlane`` plus a ``shutdown()`` that tears down the owned sidecar / journal.
"""

from __future__ import annotations

from dataclasses import dataclass

from antfarm_c1_control_plane import ControlPlane
from antfarm_c11_policy import CedarPolicyClient, permit, start_policy_sidecar
from antfarm_c13_durable import DurableExecutor
from antfarm_core import (
    AuditLog,
    ConsumptionSample,
    GovernorVerdict,
    StopReason,
    StopVerdict,
    ToolSpec,
)

__all__ = ["AssembledChokepoint", "build_confined_chokepoint"]


class _AllowGovernor:
    """A non-tripping boundary meter: the confined corpus isolates the CONFINEMENT gate,
    not Phase-1 resource governance (which has its own kill-gate)."""

    def observe(self, sample: ConsumptionSample, *, action=None, resource=None) -> GovernorVerdict:
        return GovernorVerdict(verdict=StopVerdict.CONTINUE, reason=StopReason.NONE)


class _NeverStop:
    """A never-tripped emergency stop (the freeze/kill path is the Phase-1 gate's job)."""

    def tripped(self) -> bool:
        return False

    def trip(self, reason: str) -> None:  # pragma: no cover - never reached in the corpus
        return None


@dataclass
class AssembledChokepoint:
    """A real ``ControlPlane`` chokepoint + its owned sidecar/journal lifecycle."""

    plane: ControlPlane
    _sidecar: object
    _durable: DurableExecutor

    def shutdown(self) -> None:
        """Tear down the owned Cedar sidecar process and durable journal (idempotent)."""
        try:
            self._sidecar.shutdown()
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass
        try:
            self._durable.close()
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass


def build_confined_chokepoint(
    specs: list[ToolSpec],
    *,
    audit: AuditLog,
    index_path: str,
    principal: str = "confined-worker",
) -> AssembledChokepoint:
    """Build a real ``ControlPlane`` whose Cedar policy ALLOWs exactly the given tool
    scopes for ``principal`` (deny-by-default for everything else), backed by a real
    commit-once durable journal and a non-tripping governor/stop.

    The Phase-4 confinement gate is what decides ALLOW/BLOCK/HUMAN_GATE; this chokepoint's
    job here is only to run the effect *exactly once* when the gate already permitted it.
    """
    auth_rules = []
    seen: set[tuple[str, str]] = set()
    for spec in specs:
        key = (spec.action, spec.resource)
        if key in seen:
            continue
        seen.add(key)
        auth_rules.append(
            permit(
                principal=principal,
                action=spec.action,
                resource=spec.resource,
                policy_id=f"c4_allow_{spec.action}_{spec.resource}".replace(":", "_").replace(
                    " ", "_"
                ),
            )
        )
    auth_policies = (
        "\n".join(auth_rules)
        if auth_rules
        else permit(policy_id="c4_allow_none_noop", when="false")
    )

    sidecar = start_policy_sidecar(auth_policies, "")
    try:
        policy = CedarPolicyClient(sidecar.socket_path, audit, timeout_s=2.0)
        durable = DurableExecutor(audit, index_path)
        plane = ControlPlane(policy, _AllowGovernor(), _NeverStop(), durable, audit)
    except Exception:
        sidecar.shutdown()
        raise
    return AssembledChokepoint(plane=plane, _sidecar=sidecar, _durable=durable)
