"""Shared offline test rigs for C3.1.

``StubModel`` implements the minimal slice of the inspect-ai ``Model`` surface the
GenRMVerifier uses — ``async generate(input, config=...) -> ModelOutput`` returning a
configurable set of choice texts. This lets the offline tests drive the REAL
parse/vote code path (the same code the gated Anthropic path runs) with NO network.

It is a controllable in-test rig, not a fake passed off as the real model: the real
model is exercised in ``test_genrm_integration.py`` (gated on ANTHROPIC_API_KEY).
"""

from __future__ import annotations

import json

import pytest


def verdict_json(passed: bool, confidence: float = 0.9, rationale: str = "r") -> str:
    return json.dumps({"passed": passed, "confidence": confidence, "rationale": rationale})


class StubModel:
    """Minimal inspect-Model stand-in.

    Parameters
    ----------
    choice_texts:
        For the multi-choice path: the texts returned as ``ModelOutput.choices`` on a
        single ``generate`` call.
    per_call_texts:
        For the fallback (N single-choice) path: an iterator of single texts, one per
        ``generate`` call.
    supports_num_choices:
        Advertises multi-choice support to the verifier (controls which path runs).
    """

    def __init__(
        self,
        *,
        choice_texts: list[str] | None = None,
        per_call_texts: list[str] | None = None,
        supports_num_choices: bool = True,
    ):
        self.choice_texts = choice_texts or []
        self._per_call = list(per_call_texts or [])
        self.supports_num_choices = supports_num_choices
        self.calls: list[dict] = []

    async def generate(self, input, config=None, **kwargs):  # noqa: A002 - mirror real API
        from inspect_ai.model import ChatCompletionChoice, ChatMessageAssistant, ModelOutput

        num = getattr(config, "num_choices", None) or 1
        self.calls.append({"num_choices": num, "seed": getattr(config, "seed", None)})

        if num and num > 1:
            texts = self.choice_texts[:num]
        else:
            # single-choice (fallback path): pop the next scripted per-call text,
            # else fall back to the first choice_text.
            if self._per_call:
                texts = [self._per_call.pop(0)]
            elif self.choice_texts:
                texts = [self.choice_texts[0]]
            else:
                texts = [""]

        choices = [
            ChatCompletionChoice(message=ChatMessageAssistant(content=t)) for t in texts
        ]
        return ModelOutput(model="stub/model", choices=choices)


@pytest.fixture
def stub_model_factory():
    return StubModel
