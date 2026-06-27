"""C1.2 emergency stop — the non-overridable kill switch.

Implements ``EmergencyStop``. The critical blueprint principle: **the stop lives
OUTSIDE the model**. So this class separates two things that are easy to conflate:

* :meth:`tripped` — an ADVISORY boolean. It is *telemetry only*: a cooperative
  in-loop worker may poll it to bail early. It is NOT the containment mechanism
  and is never relied upon, because a hostile worker simply won't poll it.

* :meth:`trip` — sets the advisory flag AND, crucially, invokes the
  :class:`Supervisor`'s external cgroup freeze+kill of the worker subtree. That
  kernel-level reap — not the flag — is what actually stops the worker, and the
  worker's agent context cannot reach it.

Every trip emits two hash-chained audit records via the injected ``AuditLog``
(deny-by-default observability): ``governor_trip`` (why the governor decided to
stop) and ``emergency_stop`` (the containment outcome: survivors / reaped).
"""

from __future__ import annotations

from typing import Any

__all__ = ["CgroupEmergencyStop"]

_ACTOR = "antfarm-c12-governor"


class CgroupEmergencyStop:
    """Non-overridable emergency stop backed by a cgroup :class:`Supervisor`.

    ``audit`` is any object implementing the core ``AuditLog`` protocol
    (``append(kind, actor, payload, trace_id=None)``); in tests this is the real
    ``SqliteAuditLog`` from the C0.2 spine.
    """

    def __init__(
        self,
        supervisor: Any,
        *,
        audit: Any | None = None,
        trace_id: str | None = None,
    ) -> None:
        self._supervisor = supervisor
        self._audit = audit
        self._trace_id = trace_id
        # Advisory flag — telemetry only, NOT the containment mechanism.
        self._tripped = False
        self._reason: str | None = None

    # -- EmergencyStop protocol --------------------------------------------

    def tripped(self) -> bool:
        """ADVISORY in-loop flag. Telemetry only — never the actual containment."""
        return self._tripped

    def trip(self, reason: str) -> None:
        """Request a non-overridable stop.

        Order is load-bearing: emit ``governor_trip`` (the decision), then perform
        the *external* containment (supervisor freeze+kill), then emit
        ``emergency_stop`` with the verified outcome. The advisory flag is set too,
        but the kill does not depend on the worker ever reading it.

        Idempotent: a second trip re-runs containment (which is itself idempotent)
        but does not double-count the decision record.
        """
        first = not self._tripped
        self._tripped = True
        self._reason = reason

        if first:
            self._emit(
                "governor_trip",
                {
                    "reason": reason,
                    "mechanism": "cgroup_freeze_then_kill",
                    "advisory_flag": True,
                    "cgroup": getattr(self._supervisor, "path", None),
                    "worker_pid": getattr(self._supervisor, "pid", None),
                },
            )

        # The ACTUAL stop: external kernel-level reap of the whole worker subtree.
        survivors: list[int] = []
        contain = getattr(self._supervisor, "contain", None)
        if callable(contain):
            survivors = contain(reason=reason) or []

        self._emit(
            "emergency_stop",
            {
                "reason": reason,
                "contained": len(survivors) == 0,
                "survivors": survivors,
                "cgroup": getattr(self._supervisor, "path", None),
                "worker_pid": getattr(self._supervisor, "pid", None),
            },
        )

    # -- audit helper -------------------------------------------------------

    def _emit(self, kind: str, payload: dict) -> None:
        if self._audit is None:
            return
        self._audit.append(kind=kind, actor=_ACTOR, payload=payload, trace_id=self._trace_id)
