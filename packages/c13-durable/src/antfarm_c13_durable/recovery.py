"""Crash-recovery surface for C1.3.

The recovery *mechanism* lives on :meth:`DurableExecutor.recover` (it needs the same
AuditLog + index handles the executor holds). This module names the recovery
policy explicitly and provides a small free-function entry point so callers can talk
about "recovery" as its own concern.

Recovery rule (no double-apply, ever):
  An intent journaled with NO matching committed result means we crashed *during* the
  effect (or before journaling its result). On resume each such intent is either
  re-driven idempotently — only when the caller asserts the effect is safe to repeat
  AND supplies it — or marked FAILED. A non-idempotent half-applied effect is NEVER
  blindly re-run.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from antfarm_core.control import StepResult

from .executor import DurableExecutor


def recover(
    executor: DurableExecutor,
    effects: dict[str, Callable[[], Any]] | None = None,
    *,
    safe_to_redrive: bool = False,
) -> list[StepResult]:
    """Resolve all dangling intents on ``executor``. See module docstring."""
    return executor.recover(effects, safe_to_redrive=safe_to_redrive)
