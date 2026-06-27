"""C1.1 — out-of-process policy-enforcement engine (real AWS Cedar sidecar).

The model proposes an ``ActionRequest``; the control plane disposes via an
out-of-process Cedar sidecar that owns all policy state. The agent-side
``CedarPolicyClient`` can only ask a question over a Unix-domain socket and receive an
ALLOW / DENY / ESCALATE disposition — it cannot read or widen policy. Deny-by-default
lives in the sidecar; fail-closed (error/timeout -> DENY) lives in the client.
"""

from .cedar import (
    action_request_to_cedar,
    entities_for,
    forbid,
    permit,
)
from .contract import (
    CedarPolicyClient,
    SidecarHandle,
    start_policy_sidecar,
)

__version__ = "0.0.0"

__all__ = [
    "CedarPolicyClient",
    "SidecarHandle",
    "start_policy_sidecar",
    "action_request_to_cedar",
    "entities_for",
    "permit",
    "forbid",
]
