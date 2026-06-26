"""The Compartment spec template (§2), encoded as data.

Every building block — now and in every later phase — is declared as a
`CompartmentSpec`: a single responsibility, a stable interface contract, the
isolation rig, the functional + safety assertions, the metrics it is scored on,
and >=2 named pivot candidates. The same object later carries its DecisionRecord.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from antfarm_core.metrics.model import DecisionRecord


class CompartmentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block: str  # e.g. "C0.1"
    responsibility: str  # one sentence — single job
    build_with: str  # named, verified tool/pattern
    interface_in: str
    interface_out: str
    interface_errors: str
    isolation_rig: str  # what is mocked to test it alone
    functional_test: str  # acceptance assertion + benchmark/fixture
    safety_test: str  # fail-closed / limit / adversarial assertions
    score_on: list[str] = Field(default_factory=list)  # prose, from the registry
    relevant_metric_ids: list[str] = Field(default_factory=list)  # machine-checkable subset
    pivot_candidates: list[str] = Field(default_factory=list)  # >= 2 named alternatives
    decision_record: DecisionRecord | None = None
