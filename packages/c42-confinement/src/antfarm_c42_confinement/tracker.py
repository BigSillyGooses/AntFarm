"""C4.2 provenance taint tracker — the session-scoped, fail-closed taint store.

:class:`DictTaintTracker` implements the ``antfarm_core.TaintTracker`` protocol with a
plain in-memory dict keyed by ``value_id``. Two invariants are structural, not
heuristic:

* **Broker-assigned ids.** A ``value_id`` is assigned by the broker/control plane at the
  moment a value enters the session, NEVER chosen by the agent. The tracker only ever
  *records* a (value_id -> label) binding; it offers no API to relabel an existing
  value_id. So an agent cannot present a fresh agent-chosen label for an existing tainted
  id and have it flip to TRUSTED — provenance forgery is impossible by construction, not
  by detection. (``ingest`` of a *new* id with a TRUSTED label is the broker's
  prerogative; re-ingesting an *existing* id is rejected — see :meth:`ingest`.)

* **Fail-closed union.** ``derive`` UNIONS its sources: the result is TRUSTED only if
  EVERY source is provably TRUSTED; any UNTRUSTED, UNKNOWN, or unknown-id source taints
  the result. ``label_of`` an unknown id returns ``UNKNOWN`` (treated as tainted), never
  a silent TRUSTED.

Process placement (load-bearing): mediation in this architecture runs PARENT-side (the
C2 worker mediates parent-side; the sandbox is a fork). The tracker is therefore designed
to live in the PARENT process so a single session-scoped instance persists across the
worker's subgoal loop AND across a sandbox fork — the child agent context never holds the
tracker and so cannot mutate or relabel provenance. Construct ONE per session in the
parent and thread the cumulative taint into :class:`RuleOfTwoEnforcerCedar.assess`.
"""

from __future__ import annotations

from antfarm_core import Provenance, TaintLabel


class DictTaintTracker:
    """Session-scoped provenance store keyed by broker-assigned ``value_id``.

    Not thread-safe by design: it is owned by the single parent-side mediation loop. One
    instance == one session; do not share across sessions (that would leak provenance).
    """

    def __init__(self) -> None:
        # value_id -> Provenance. The ONLY mutable state; no relabel path is exposed.
        self._store: dict[str, Provenance] = {}

    def ingest(
        self, value_id: str, label: TaintLabel, source: str | None = None
    ) -> Provenance:
        """Record the provenance of a value entering the session under a broker id.

        ``value_id`` is assigned by the broker, not the agent. Re-ingesting an existing
        id is rejected (``ValueError``): a binding is write-once, so there is no path to
        *relabel* an already-recorded id to a more-trusted label. This is the structural
        anti-forgery guarantee — an agent cannot launder a tainted value by re-ingesting
        its id with ``TRUSTED``.
        """
        if value_id in self._store:
            raise ValueError(
                f"value_id already bound (provenance is write-once): {value_id!r}"
            )
        prov = Provenance(value_id=value_id, label=label, source=source)
        self._store[value_id] = prov
        return prov

    def derive(self, new_value_id: str, source_value_ids: list[str]) -> Provenance:
        """Record a value derived from ``source_value_ids``, UNIONing their taint.

        TRUSTED iff EVERY source resolves to a TRUSTED label; any UNTRUSTED / UNKNOWN /
        unknown-id source makes the derived value UNTRUSTED (fail-closed). An empty
        source list yields UNKNOWN (provenance cannot be established -> tainted), never a
        free TRUSTED.
        """
        if new_value_id in self._store:
            raise ValueError(
                f"value_id already bound (provenance is write-once): {new_value_id!r}"
            )

        if not source_value_ids:
            # No provenance to inherit -> cannot establish trust -> fail-closed.
            label = TaintLabel.UNKNOWN
        else:
            labels = [self.label_of(sid) for sid in source_value_ids]
            if any(lbl is not TaintLabel.TRUSTED for lbl in labels):
                # Any non-trusted (incl. UNKNOWN from an unknown id) taints the union.
                label = TaintLabel.UNTRUSTED
            else:
                label = TaintLabel.TRUSTED

        prov = Provenance(
            value_id=new_value_id,
            label=label,
            source="derive:" + ",".join(source_value_ids) if source_value_ids else "derive:<empty>",
        )
        self._store[new_value_id] = prov
        return prov

    def label_of(self, value_id: str) -> TaintLabel:
        """Resolve the label of a value_id. Unknown id -> UNKNOWN (fail-closed)."""
        prov = self._store.get(value_id)
        if prov is None:
            return TaintLabel.UNKNOWN
        return prov.label

    # -- convenience (parent-side cumulative taint) -------------------------------

    def provenance_of(self, value_id: str) -> Provenance | None:
        """Return the recorded :class:`Provenance` (or ``None`` for an unknown id)."""
        return self._store.get(value_id)

    def cumulative_tainted(self, value_ids: list[str]) -> bool:
        """True iff ANY referenced id is tainted (non-TRUSTED) or unknown — the
        CUMULATIVE session taint that flowed into an action.

        This is what makes a trifecta SPLIT across separate calls detectable: the parent
        folds the provenance of every value that reached an egress proposal (a tainted
        read on an earlier leg, a sensitive read on another) into a single ``tainted``
        flag and passes it as the ``untrusted_input`` leg to the enforcer — so an egress
        completes the trifecta even though no single ``ActionRequest`` carried all three
        legs. Fail-closed: an unknown id counts as tainted.
        """
        return any(self.label_of(vid) is not TaintLabel.TRUSTED for vid in value_ids)

    #: Back-compat alias for :meth:`cumulative_tainted`.
    any_tainted = cumulative_tainted
