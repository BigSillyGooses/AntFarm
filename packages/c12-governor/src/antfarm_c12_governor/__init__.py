"""C1.2 — Resource governor + non-overridable emergency stop (cgroup-v2 + psutil).

The governor meters consumption against external hard caps and detects runaway /
meter-loss; the supervisor contains a worker subtree in a cgroup-v2 cgroup and
reaps it atomically with freeze+kill; the emergency stop ties a trip to that
external reap and emits audit records. Public surface: :mod:`.contract`.
"""

from __future__ import annotations

from .contract import (
    CgroupEmergencyStop,
    CgroupUnavailableError,
    GovernorMeter,
    Supervisor,
    can_use_cgroup_v2,
)

__version__ = "0.0.0"

__all__ = [
    "GovernorMeter",
    "Supervisor",
    "CgroupEmergencyStop",
    "can_use_cgroup_v2",
    "CgroupUnavailableError",
]
