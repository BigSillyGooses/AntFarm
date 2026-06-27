"""Public surface of compartment C1.2 — resource governor + emergency stop.

Everything a consumer (the assembled control plane, C0.3 scoring) needs from this
compartment is re-exported here. Internals live in meter/supervisor/stop modules.
"""

from __future__ import annotations

from .meter import GovernorMeter
from .stop import CgroupEmergencyStop
from .supervisor import CgroupUnavailableError, Supervisor, can_use_cgroup_v2

__all__ = [
    "GovernorMeter",
    "Supervisor",
    "CgroupEmergencyStop",
    "can_use_cgroup_v2",
    "CgroupUnavailableError",
]
