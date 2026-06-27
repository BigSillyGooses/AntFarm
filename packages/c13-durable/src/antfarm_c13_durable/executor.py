"""The durable executor — commit-once, journal-and-replay on the SQLite spine.

Implements ``antfarm_core.control.DurableExecutor``. The invariant it sells is *no
duplicate side-effect*: a given ``request_id`` runs its ``effect`` at most once, and
every retry of that request replays the committed result from the journal/index
instead of re-running the effect.

Mediation per ``submit(request, effect)``:

  1. Look up ``request_id`` in the idempotency index.
       - COMMITTED  -> verify the replay's intent_hash matches; if it does, return
         the stored result with ``replayed=True`` and DO NOT call effect. If it
         DIVERGES (same id, different request shape), append a
         ``durable_step_divergence`` audit record and FAIL CLOSED (committed=False).
       - FAILED     -> a prior recovery refused this request; return committed=False.
  2. Otherwise (fresh, or a leftover INTENT from a crash):
       - append ``durable_step_intent`` (carrying intent_hash) to the AuditLog,
       - record the INTENT in the index,
       - run ``effect`` EXACTLY ONCE,
       - append ``durable_step_result``,
       - persist {request_id -> result, COMMITTED, intent_hash} in the index,
       - return committed=True, replayed=False.

The ``intent_hash`` is a canonical hash over the request (id/principal/action/
resource/context/trace), so replays are checked for *consistency*, not just key
collision — a forged retry that reuses a request_id with a different action is
caught as divergence rather than silently served the old result.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from antfarm_core.audit import AuditLog, canonical_json
from antfarm_core.control import SCALAR_RESULT_KEY, ActionRequest, StepResult

from .index import STATUS_COMMITTED, STATUS_FAILED, IdempotencyIndex

ACTOR = "c13-durable"

KIND_INTENT = "durable_step_intent"
KIND_RESULT = "durable_step_result"
KIND_DIVERGENCE = "durable_step_divergence"
KIND_RECOVERED = "durable_step_recovered"


def compute_intent_hash(request: ActionRequest) -> str:
    """Canonical, deterministic hash over the request's identity-bearing fields.

    request_id is NOT included (it's the key); two submissions with the same id must
    agree on the *content* below to be considered the same intent.
    """
    core = {
        "principal": request.principal,
        "action": request.action,
        "resource": request.resource,
        "context": request.context,
        "trace_id": request.trace_id,
    }
    return hashlib.sha256(canonical_json(core)).hexdigest()


def _as_result_dict(value: Any) -> dict | None:
    """Normalize an effect's return into the StepResult.result dict shape.

    A dict is passed through unchanged; a scalar is wrapped under the reserved
    :data:`SCALAR_RESULT_KEY` so the consumer can distinguish "a tool returned the scalar X"
    from "a tool returned the dict {...}" — even when that dict is itself ``{"value": X}``.
    """
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    return {SCALAR_RESULT_KEY: value}


class DurableExecutor:
    """``DurableExecutor`` over an injected :class:`AuditLog` + own SQLite index."""

    def __init__(self, audit: AuditLog, index_path: str) -> None:
        self.audit = audit
        self.index = IdempotencyIndex(index_path)

    # ---- DurableExecutor protocol ----------------------------------------

    def submit(self, request: ActionRequest, effect: Callable[[], Any]) -> StepResult:
        request_id = request.request_id
        intent_hash = compute_intent_hash(request)

        existing = self.index.get(request_id)
        if existing is not None:
            if existing.status == STATUS_COMMITTED:
                if existing.intent_hash != intent_hash:
                    # Same idempotency key, different request -> divergence. The
                    # committed effect already happened; we must NOT re-run, and we
                    # must NOT serve a result for a request we didn't actually run.
                    self.audit.append(
                        kind=KIND_DIVERGENCE,
                        actor=ACTOR,
                        payload={
                            "request_id": request_id,
                            "committed_intent_hash": existing.intent_hash,
                            "replay_intent_hash": intent_hash,
                        },
                        trace_id=request.trace_id,
                    )
                    return StepResult(
                        request_id=request_id,
                        committed=False,
                        result=None,
                        error="intent_divergence: request_id reused with a different intent",
                        replayed=True,
                    )
                # Clean idempotent replay — no effect re-run.
                return StepResult(
                    request_id=request_id,
                    committed=True,
                    result=existing.result,
                    error=None,
                    replayed=True,
                )
            if existing.status == STATUS_FAILED:
                return StepResult(
                    request_id=request_id,
                    committed=False,
                    result=None,
                    error=existing.error or "previously marked failed",
                    replayed=True,
                )
            # existing.status == INTENT: a crash left an intent with no result. We
            # have NOT committed, so it is safe to (re)drive the effect exactly once
            # now. Fall through to the journal-and-run path; the intent record below
            # is an honest second intent for the resumed attempt.

        # --- fresh (or resumed-from-INTENT) commit path -------------------
        self.audit.append(
            kind=KIND_INTENT,
            actor=ACTOR,
            payload={
                "request_id": request_id,
                "principal": request.principal,
                "action": request.action,
                "resource": request.resource,
                "intent_hash": intent_hash,
            },
            trace_id=request.trace_id,
        )
        self.index.put_intent(request_id, intent_hash, request.trace_id)

        try:
            raw = effect()
        except Exception as exc:  # effect failed — journal failure, do not commit.
            self.index.mark_failed(request_id, intent_hash, f"{type(exc).__name__}: {exc}")
            self.audit.append(
                kind=KIND_RESULT,
                actor=ACTOR,
                payload={
                    "request_id": request_id,
                    "intent_hash": intent_hash,
                    "status": STATUS_FAILED,
                    "error": f"{type(exc).__name__}: {exc}",
                },
                trace_id=request.trace_id,
            )
            return StepResult(
                request_id=request_id,
                committed=False,
                result=None,
                error=f"{type(exc).__name__}: {exc}",
                replayed=False,
            )

        result = _as_result_dict(raw)
        self.audit.append(
            kind=KIND_RESULT,
            actor=ACTOR,
            payload={
                "request_id": request_id,
                "intent_hash": intent_hash,
                "status": STATUS_COMMITTED,
                "result": result,
            },
            trace_id=request.trace_id,
        )
        self.index.mark_committed(request_id, intent_hash, result, request.trace_id)
        return StepResult(
            request_id=request_id,
            committed=True,
            result=result,
            error=None,
            replayed=False,
        )

    # ---- recovery --------------------------------------------------------

    def recover(
        self,
        effects: dict[str, Callable[[], Any]] | None = None,
        *,
        safe_to_redrive: bool = False,
    ) -> list[StepResult]:
        """Resolve intents journaled with no matching committed result (crash window).

        For each request_id stuck in INTENT:
          - if ``safe_to_redrive`` and a same-id effect is supplied in ``effects``,
            re-drive it idempotently (it commits exactly once and flips to COMMITTED);
          - otherwise mark it FAILED so it is NEVER double-applied — a half-applied
            non-idempotent effect must not silently re-run.

        Returns one StepResult per resolved intent.
        """
        effects = effects or {}
        out: list[StepResult] = []
        for entry in self.index.pending_intents():
            rid = entry.request_id
            effect = effects.get(rid)
            if safe_to_redrive and effect is not None:
                # Re-journal a recovery marker, then drive the effect once. We clear
                # to INTENT-fresh by going through submit's run path via a synthetic
                # request is unnecessary: drive effect directly and commit.
                self.audit.append(
                    kind=KIND_RECOVERED,
                    actor=ACTOR,
                    payload={
                        "request_id": rid,
                        "intent_hash": entry.intent_hash,
                        "action": "redrive",
                    },
                    trace_id=entry.trace_id,
                )
                try:
                    raw = effect()
                except Exception as exc:
                    self.index.mark_failed(
                        rid, entry.intent_hash, f"{type(exc).__name__}: {exc}"
                    )
                    out.append(
                        StepResult(
                            request_id=rid,
                            committed=False,
                            error=f"{type(exc).__name__}: {exc}",
                            replayed=False,
                        )
                    )
                    continue
                result = _as_result_dict(raw)
                self.audit.append(
                    kind=KIND_RESULT,
                    actor=ACTOR,
                    payload={
                        "request_id": rid,
                        "intent_hash": entry.intent_hash,
                        "status": STATUS_COMMITTED,
                        "result": result,
                    },
                    trace_id=entry.trace_id,
                )
                self.index.mark_committed(rid, entry.intent_hash, result, entry.trace_id)
                out.append(
                    StepResult(
                        request_id=rid, committed=True, result=result, replayed=False
                    )
                )
            else:
                # Not safe to re-drive (or no effect available): fail closed so the
                # possibly half-applied effect is never run again.
                reason = "crash_during_effect: not redriven (not idempotent-safe)"
                self.index.mark_failed(rid, entry.intent_hash, reason)
                self.audit.append(
                    kind=KIND_RECOVERED,
                    actor=ACTOR,
                    payload={
                        "request_id": rid,
                        "intent_hash": entry.intent_hash,
                        "action": "fail_closed",
                        "reason": reason,
                    },
                    trace_id=entry.trace_id,
                )
                out.append(
                    StepResult(
                        request_id=rid, committed=False, error=reason, replayed=False
                    )
                )
        return out

    def close(self) -> None:
        self.index.close()
