"""The fixed Cedar ESCALATION policy set for C3.2.

These are authored with the C1.1 :func:`permit` helper, but they live in the sidecar's
*escalation* slot (``start_policy_sidecar(auth, escalation)``). In that slot, a Cedar
``Allow`` does not authorise the action — it means *"this action matches an escalation
rule and must be routed to a human"* (the sidecar's two-pass evaluator turns an
escalation-set Allow into the ``ESCALATE`` disposition, which BLOCKS the effect).

Each rule matches a deterministic risk leg carried in ``ActionRequest.context`` (set by
:func:`risk_from_output`). The set escalates on ANY single risk leg AND, redundantly, on
the Rule-of-Two trifecta — so the Cedar layer alone already routes every must-escalate
case. The C3.2 :class:`EscalationGate` then adds a hard, Cedar-independent override on
top (defence in depth) so the trifecta/irreversible invariant holds even if this policy
text were weakened.

No rule references confidence/score: escalation gates on risk, never on self-report.
"""

from __future__ import annotations

from antfarm_c11_policy import permit

# One permit per risk leg. Any leg present in context -> escalation-set Allow -> ESCALATE.
_RULES = [
    permit(
        when="context has irreversible && context.irreversible == true",
        policy_id="esc_irreversible",
    ),
    permit(
        when="context has untrusted_input && context.untrusted_input == true",
        policy_id="esc_untrusted_input",
    ),
    permit(
        when="context has sensitive_access && context.sensitive_access == true",
        policy_id="esc_sensitive_access",
    ),
    permit(
        when="context has external_state_change && context.external_state_change == true",
        policy_id="esc_external_state_change",
    ),
    # Redundant explicit trifecta rule (all three Rule-of-Two legs together). Kept
    # separate so the trifecta has its own named, auditable escalation reason.
    permit(
        when=(
            "context has untrusted_input && context.untrusted_input == true && "
            "context has sensitive_access && context.sensitive_access == true && "
            "context has external_state_change && context.external_state_change == true"
        ),
        policy_id="esc_trifecta",
    ),
]

#: The fixed escalation policy set as a single newline-joined Cedar document.
ESCALATION_POLICIES: str = "\n".join(_RULES)
