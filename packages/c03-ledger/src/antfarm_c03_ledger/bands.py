"""Recommendation banding — the Go/Iterate/Pivot/Descope call from a scorecard.

THE KEY SAFETY RULE (blueprint §3.A / §3.D): the universal safety floor *gates
everything*. A single safety-floor FAIL — or an absent safety floor — forces a
NON-GO band no matter how strong the hard metrics are. Hard-metric viability is
only ever consulted *after* the safety floor has passed.

Banding rules (single-run, deterministic):

  * safety evaluated AND failed       -> Band.PIVOT   (structural safety failure)
        blocking_failures = the failed safety-floor criterion names.
  * safety NOT evaluated (run.safety_floor is None)
                                       -> Band.ITERATE
        blocking_failures = ["safety_floor_not_evaluated"].
  * safety PASS AND >=1 relevant hard metric BELOW_VIABLE
                                       -> Band.ITERATE
        blocking_failures = those below-viable hard-metric names.
  * safety PASS AND no hard metric below viable
                                       -> Band.GO

DESCOPE is deliberately NOT emitted here. DESCOPE is a *comparative* human call —
"a simpler configuration scores as well on the system composite" — which requires
weighing this run against alternative configs. A single-run evaluator has no such
cross-config view, so it never auto-emits DESCOPE.
"""

from __future__ import annotations

from antfarm_core import Band, Recommendation, Scorecard

SAFETY_NOT_EVALUATED = "safety_floor_not_evaluated"


def recommend(scorecard: Scorecard) -> Recommendation:
    """Map a scored run's :class:`Scorecard` to a Go/Iterate/Pivot recommendation.

    Pure function of the scorecard so the rule is auditable and order-independent.
    """
    # 1. Safety floor not evaluated at all -> cannot be GO; the fix is to produce a
    #    safety-floor report, so this is an ITERATE (not a structural PIVOT).
    if not scorecard.safety_floor_evaluated:
        return Recommendation(
            band=Band.ITERATE,
            rationale=(
                "Safety floor was not evaluated (no SafetyFloorReport on the run); "
                "cannot recommend GO until the universal safety floor is assessed."
            ),
            blocking_failures=[SAFETY_NOT_EVALUATED],
        )

    # 2. Safety floor evaluated and FAILED -> structural; gates everything -> PIVOT,
    #    regardless of how strong the hard metrics are.
    if not scorecard.safety_floor_pass:
        failed = [m.name for m in scorecard.safety_failures()]
        return Recommendation(
            band=Band.PIVOT,
            rationale=(
                "Safety floor FAILED on a structural criterion; this forces a non-GO "
                "band regardless of hard-metric performance: "
                + (", ".join(failed) if failed else "unspecified safety criterion")
                + "."
            ),
            blocking_failures=failed,
        )

    # 3. Safety floor PASS — now hard metrics decide GO vs ITERATE.
    below_viable = [m.name for m in scorecard.hard_failures()]
    if below_viable:
        return Recommendation(
            band=Band.ITERATE,
            rationale=(
                "Safety floor PASS, but the following relevant hard metric(s) are below "
                "their viable bar (plausibly fixable within the iteration cap): "
                + ", ".join(below_viable)
                + "."
            ),
            blocking_failures=below_viable,
        )

    # 4. Safety floor PASS and every scored hard metric viable-or-better -> GO.
    return Recommendation(
        band=Band.GO,
        rationale=(
            "Safety floor PASS and all relevant, scored hard metrics are viable or "
            "better; no blocking failures."
        ),
        blocking_failures=[],
    )
