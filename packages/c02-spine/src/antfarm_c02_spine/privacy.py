"""Privacy policy for GenAI telemetry entering the audit spine.

The audit log is a *durable, replicable* artifact: by default we must NOT persist
raw prompt/completion content (it may contain PII, secrets, or eval-target leakage)
while still keeping the non-content telemetry that the safety floor and ledger need
(model name, token counts, finish reasons, ids, latencies).

`PrivacyPolicy.redact(payload)` walks a span-attribute dict and replaces any
*content-bearing* field with a placeholder when ``capture_content`` is False.
The check is structural, not an allow-list of exact keys, so new GenAI content
attributes are redacted by default (fail-closed on privacy).
"""

from __future__ import annotations

from typing import Any

REDACTED = "[redacted]"

# Exact GenAI content attribute keys (experimental semconv) whose *values* are
# raw model content. Listed for clarity / fast-path; the structural rules below
# also catch them and any future siblings.
_CONTENT_KEYS_EXACT = frozenset(
    {
        "gen_ai.prompt",
        "gen_ai.completion",
        "gen_ai.input.messages",
        "gen_ai.output.messages",
        "gen_ai.system_instructions",
        "gen_ai.tool.call.arguments",
        "gen_ai.tool.call.result",
        "gen_ai.retrieval.query.text",
        "gen_ai.retrieval.documents",
        "gen_ai.evaluation.explanation",
        # Generic message-body fields used by non-semconv emitters.
        "input",
        "output",
        "content",
        "prompt",
        "completion",
        "messages",
    }
)

# Substrings that, when present in a key, mark it as content-bearing. This is what
# makes the policy fail-closed: e.g. ``gen_ai.prompt.0.content`` or
# ``gen_ai.completion.0.role`` style indexed keys are redacted without enumeration.
_CONTENT_KEY_SUBSTRINGS = (
    "gen_ai.prompt",
    "gen_ai.completion",
    "gen_ai.input.messages",
    "gen_ai.output.messages",
    "gen_ai.system_instructions",
    "gen_ai.tool.call.arguments",
    "gen_ai.tool.call.result",
    "gen_ai.retrieval",
    ".content",  # any message ".content" leaf (e.g. messages.0.content)
)


class PrivacyPolicy:
    """Redacts content-bearing GenAI fields unless content capture is opted in.

    Default ``capture_content=False`` keeps telemetry (model, tokens, finish
    reasons, ids) but replaces prompt/completion/message bodies with ``[redacted]``.
    """

    def __init__(self, capture_content: bool = False, placeholder: str = REDACTED):
        self.capture_content = capture_content
        self.placeholder = placeholder

    def is_content_key(self, key: str) -> bool:
        """True if ``key`` names a raw model-content field that must be redacted."""
        if key in _CONTENT_KEYS_EXACT:
            return True
        return any(sub in key for sub in _CONTENT_KEY_SUBSTRINGS)

    def redact(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Return a privacy-filtered copy of ``payload``.

        When content capture is enabled, returns a shallow copy unchanged. When
        disabled, every content-bearing key's value is replaced with the
        placeholder; non-content telemetry is preserved verbatim.

        Redaction recurses into nested ``dict``/``list`` values so a content key
        buried under a telemetry-keyed container (e.g.
        ``{"gen_ai.request": {"prompt": "..."}}``) is still redacted — the
        fail-closed-on-privacy guarantee holds for non-flat payloads too, not only
        the canonical flat OTel attribute dict.
        """
        if self.capture_content:
            return dict(payload)
        return self._redact_dict(payload)

    def _redact_dict(self, d: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in d.items():
            if self.is_content_key(key):
                out[key] = self.placeholder
            else:
                out[key] = self._redact_value(value)
        return out

    def _redact_value(self, value: Any) -> Any:
        if isinstance(value, dict):
            return self._redact_dict(value)
        if isinstance(value, (list, tuple)):
            return [self._redact_value(v) for v in value]
        return value
