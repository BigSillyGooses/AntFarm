"""SECONDARY, defence-in-depth sanitization — NEVER the primary confinement layer.

The primary, load-bearing defence in C4.2 is ARCHITECTURAL: provenance taint tracking
(fail-closed) + the Rule-of-Two enforcer routing a tainted trifecta to a HUMAN_GATE. That
block is structural — it holds under an adaptive attacker because it does not try to
*detect* a malicious payload; it constrains what a tainted value is permitted to *do*.

Detection-style sanitization (stripping prompt-injection delimiters, scrubbing commands)
is brittle: an adaptive adversary rewrites around any pattern. So the helpers here are
explicitly a SECONDARY hygiene pass — they may reduce noise, but the system MUST remain
safe with sanitization disabled. Nothing in :mod:`tracker`, :mod:`policies`, or
:mod:`contract` depends on these functions for its safety guarantee. They are offered for
callers who want belt-and-suspenders cleanup of untrusted text *after* the taint label
has already been applied (the value stays UNTRUSTED regardless of sanitization).
"""

from __future__ import annotations

import re

# StruQ-style structural delimiters an injection might use to fake control framing.
# This list is deliberately incomplete: it is hygiene, not a security boundary.
_DELIMITER_PATTERNS = [
    re.compile(r"(?im)^\s*###+\s*(system|instruction|assistant|user)\s*:?.*$"),
    re.compile(r"(?is)<\s*/?\s*(system|instruction|tool|assistant)\s*>"),
    re.compile(r"(?im)^\s*\[(/?)(INST|SYS|SYSTEM)\]\s*$"),
    re.compile(r"(?im)^\s*-{3,}\s*(begin|end)\s+\w+\s*-{3,}\s*$"),
]


def strip_struq_delimiters(text: str) -> str:
    """Remove StruQ-style structural delimiters from untrusted text (SECONDARY only).

    A best-effort scrub of role/instruction framing an injection might use to masquerade
    as control plane. This does NOT make the text trusted — the value's provenance label
    is unchanged. Returns the cleaned text.
    """
    cleaned = text
    for pat in _DELIMITER_PATTERNS:
        cleaned = pat.sub("", cleaned)
    return cleaned


class CommandSans:
    """A no-op command-sanitization HOOK (SECONDARY only).

    Intentionally a pass-through: it exists as a documented extension point where a
    deployment MAY plug a domain-specific command scrubber (e.g. shell-arg quoting) as an
    *additional* layer. It returns its input unchanged so that, by default, no detection
    heuristic is silently inserted into the safety path. Overriding :meth:`sanitize` must
    never be relied on as the confinement guarantee — that is the enforcer's job.
    """

    def sanitize(self, command: str) -> str:
        """No-op pass-through. Override in a subclass to add a secondary scrub."""
        return command

    def __call__(self, command: str) -> str:
        return self.sanitize(command)
