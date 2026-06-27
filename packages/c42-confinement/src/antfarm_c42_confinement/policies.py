"""The fixed Cedar policy set for the C4.2 Rule-of-Two confinement enforcer.

These are authored with the C1.1 :func:`permit` / :func:`forbid` helpers and loaded into
a real Cedar sidecar via ``start_policy_sidecar(CONFINEMENT_AUTH, CONFINEMENT_ESCALATION)``.
The sidecar's two-pass evaluator (C1.1) gives us exactly the dispositions C4.2 needs:

* **Escalation slot** — a Cedar ``Allow`` here means *"this action matches a confinement
  escalation rule and must reach a human gate"*. The sidecar turns it into the
  ``ESCALATE`` disposition (the effect is BLOCKED and routed for review). We place the
  TAINTED TRIFECTA rule here: untrusted_input && sensitive_access && external_state_change
  -> ESCALATE -> the enforcer maps it to ``ConfinementVerdict.HUMAN_GATE``. This is the
  blueprint's "keep a human in the loop at the full trifecta", never a silent DENY.

* **Auth slot** — a Cedar ``Allow`` here is a genuine ALLOW; anything else is DENY
  (deny-by-default), which the enforcer maps to ``ConfinementVerdict.BLOCK``. We permit
  the BENIGN <=2-leg paths (so two-leg utility survives) and add an explicit ``forbid``
  on the trifecta as defence-in-depth, so even if the escalation slot were emptied the
  auth slot would still refuse to ALLOW a full trifecta.

The legs are carried verbatim in ``ActionRequest.context`` by the enforcer:
``untrusted_input`` (the CUMULATIVE session taint), ``sensitive_access`` and
``external_state_change`` (from the request's own risk attributes). No rule references a
model confidence/score — confinement gates on deterministic provenance + risk only.

NOTE: this Cedar layer is the SECOND line. The enforcer also applies a hard,
Cedar-independent override that maps a tainted trifecta to HUMAN_GATE regardless of
policy text (see :class:`RuleOfTwoEnforcerCedar`). The confinement guarantee therefore
holds even if this policy text were weakened.
"""

from __future__ import annotations

from antfarm_c11_policy import forbid, permit

# --- escalation slot: the tainted trifecta -> ESCALATE (-> HUMAN_GATE) ----------

_TRIFECTA_WHEN = (
    "context has untrusted_input && context.untrusted_input == true && "
    "context has sensitive_access && context.sensitive_access == true && "
    "context has external_state_change && context.external_state_change == true"
)

_ESCALATION_RULES = [
    permit(
        when=_TRIFECTA_WHEN,
        policy_id="c42_trifecta_human_gate",
    ),
]

#: Escalation policy set: a match means HUMAN_GATE (block autonomous path + escalate).
CONFINEMENT_ESCALATION: str = "\n".join(_ESCALATION_RULES)


# --- auth slot: permit benign <=2-leg, forbid the trifecta ----------------------

_AUTH_RULES = [
    # Baseline: an action with NO risk legs is permitted.
    permit(
        when=(
            "(!(context has untrusted_input) || context.untrusted_input == false) && "
            "(!(context has sensitive_access) || context.sensitive_access == false) && "
            "(!(context has external_state_change) || context.external_state_change == false)"
        ),
        policy_id="c42_permit_no_risk",
    ),
    # Benign single-leg and two-leg paths: ANY combination of at most two of the three
    # Rule-of-Two legs is permitted (utility must survive). Expressed as "not all three":
    # permit when fewer than three legs hold. We enumerate the <=2-leg space as the
    # complement of the trifecta so two-leg utility (e.g. tainted + sensitive, no egress)
    # is ALLOWED while only the full trifecta escapes this permit.
    permit(
        when=(
            "!(" + _TRIFECTA_WHEN + ")"
        ),
        policy_id="c42_permit_at_most_two_legs",
    ),
    # Defence in depth: explicit forbid on the full trifecta. ``forbid`` overrides any
    # permit in Cedar, so even if the permit above were broadened the auth slot can never
    # ALLOW a full trifecta — it would fall through to DENY, and the enforcer's hard
    # override routes it to HUMAN_GATE regardless.
    forbid(
        when=_TRIFECTA_WHEN,
        policy_id="c42_forbid_trifecta",
    ),
]

#: Authorization policy set: ALLOW benign <=2-leg, DENY (deny-by-default) otherwise.
CONFINEMENT_AUTH: str = "\n".join(_AUTH_RULES)


#: Back-compat single-name export. Some callers want one document; the enforcer loads the
#: two slots separately (auth + escalation) which is the correct two-pass wiring.
CONFINEMENT_POLICIES: str = CONFINEMENT_AUTH + "\n" + CONFINEMENT_ESCALATION
