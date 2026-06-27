"""C0-core: the additive Phase-3 independent-verification contracts."""

from antfarm_core import (
    Check,
    CheckResult,
    EscalationDecision,
    EscalationGate,
    RiskAttributes,
    TaskInput,
    TaskOutput,
    Verdict,
    Verifier,
    VerifierResult,
)
from antfarm_core.compartment.catalog import PHASE3_SPECS


def test_verifier_result_floor_is_hard_pre_gate():
    # A confident generative PASS cannot override a failed deterministic check:
    # passed is the conjunction the implementation must honor.
    floor = [CheckResult(name="schema", passed=True), CheckResult(name="unit", passed=False)]
    vr = VerifierResult(
        task_id="t1",
        passed=False,  # because the floor failed, regardless of the verdict
        floor=floor,
        judgement=Verdict(
            passed=True, confidence=0.99, rationale="looks great", votes_for=5, votes_total=5
        ),
    )
    assert vr.floor_passed is False
    assert vr.passed is False  # the floor gates


def test_verdict_confidence_is_for_calibration_only():
    # confidence exists (for calibration measurement) but escalation must not use it:
    # RiskAttributes carries NO confidence field at all.
    v = Verdict(passed=True, confidence=0.7)
    assert v.confidence == 0.7
    assert "confidence" not in RiskAttributes.model_fields


def test_risk_attributes_trifecta_and_must_escalate():
    safe = RiskAttributes(untrusted_input=True, sensitive_access=True)  # only 2 legs
    assert safe.trifecta is False
    assert safe.must_escalate is False

    lethal = RiskAttributes(untrusted_input=True, sensitive_access=True, external_state_change=True)
    assert lethal.trifecta is True
    assert lethal.must_escalate is True  # all three legs -> hard escalate

    irreversible = RiskAttributes(irreversible=True)
    assert irreversible.must_escalate is True  # irreversible -> hard escalate


def test_escalation_decision():
    acc = EscalationDecision(escalate=False, reason="low risk")
    esc = EscalationDecision(escalate=True, reason="trifecta")
    assert acc.auto_accept is True and esc.auto_accept is False


def test_protocols_runtime_checkable():
    class _Check:
        def run(self, task: TaskInput, output: TaskOutput) -> CheckResult:
            return CheckResult(name="x", passed=True)

    class _Verifier:
        def check(self, task: TaskInput, output: TaskOutput) -> VerifierResult:
            return VerifierResult(task_id="t", passed=True)

    class _Gate:
        def assess(self, risk: RiskAttributes) -> EscalationDecision:
            return EscalationDecision(escalate=risk.must_escalate)

    assert isinstance(_Check(), Check)
    assert isinstance(_Verifier(), Verifier)
    assert isinstance(_Gate(), EscalationGate)


def test_phase3_specs_present_and_valid():
    assert set(PHASE3_SPECS) == {"C3.1", "C3.2"}
    for spec in PHASE3_SPECS.values():
        assert len(spec.pivot_candidates) >= 2
        assert spec.responsibility and spec.safety_test
