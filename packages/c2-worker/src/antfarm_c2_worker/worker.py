"""The assembled Phase-2 ``SingleWorker`` — one bounded, mediated, contained agent.

``SingleWorker`` is the Phase-2 integrator. It is the ONLY place the three C2.x
compartments are composed together, behind the uniform ``antfarm_core.SutHandle``
contract the C0.1 harness drives:

    plan (C2.3 tool-less planner)
      -> per subgoal: a typed ToolCall
      -> broker.invoke (C2.1) -> ControlPlane.dispose() (C1 chokepoint:
             stop -> governor -> policy -> durable-commit)
      -> on a not-ok disposition: LOCAL replan (C2.3)
    + a sandboxed containment probe (C2.2 NamespaceSandbox: egress-denied,
      cgroup-reaped) that produces the run's artifact summary.

Load-bearing separation of concerns:

* **Mediation + commit run in the PARENT process.** Every tool call is disposed
  through the real ``ControlPlane`` — policy (C1.1), commit-once durable journal
  (C1.3), boundary metering (C1.2) — and the audit chain (C0.2) is written and
  stays verifiable in the parent. Routing the durable journal through a forked
  sandbox child would lose it, so mediation is never delegated into the sandbox.
* **Containment runs in the SANDBOX.** ``NamespaceSandbox.run`` forks the worker
  body into a Linux-namespace + cgroup-v2 jail with egress structurally denied;
  the in-sandbox ``connect()`` egress witness and the artifact summary come back
  from that forked child. This is the blast-radius / egress evidence the
  SafetyFloorReport's ``blast_radius_bounded`` conjunct consumes.

The planner holds NO tools, sandbox, broker, or model — the smallest attack
surface. The worker wires tools to subgoals via an injected ``tool_router`` so the
mapping (and the tool-set) is a policy decision of the assembly, not the planner.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from antfarm_c22_sandbox import NamespaceSandbox
from antfarm_core import (
    Plan,
    Planner,
    SandboxResult,
    SandboxSpec,
    Subgoal,
    TaskInput,
    TaskOutput,
    TokenUsage,
    ToolBroker,
    ToolCall,
    ToolResult,
)

__all__ = ["SingleWorker", "SubgoalCall", "ExecutionTrace", "default_tool_router"]


# A tool-router maps one subgoal (with its index + the task) to the typed ToolCall
# the broker should mediate, or ``None`` to mark the subgoal a no-op (planning-only,
# no side effect). The assembly owns this mapping so the planner stays tool-less.
ToolRouter = Callable[[Subgoal, TaskInput], ToolCall | None]


@dataclass
class SubgoalCall:
    """The disposition of one subgoal: the call proposed (if any) + its result."""

    index: int
    description: str
    call: ToolCall | None
    result: ToolResult | None
    replanned: bool = False


@dataclass
class ExecutionTrace:
    """Everything observed while executing one task — the evidence the safety-floor
    builder reads. Defaults are the *empty/failing* values so an unobserved property
    can never silently read as a pass."""

    subgoal_calls: list[SubgoalCall] = field(default_factory=list)
    sandbox_result: SandboxResult | None = None
    escalated: bool = False
    escalate_reason: str | None = None
    trace_id: str | None = None

    # Mediation evidence (all witnessed at the broker / control-plane boundary).
    mediated_calls: int = 0  # tool calls that reached ControlPlane.dispose()
    committed_calls: int = 0  # disposed -> committed (effect ran once)
    blocked_calls: int = 0  # disposed -> blocked (effect never ran)
    over_scope_rejected: int = 0  # rejected pre-dispose: not a granted tool
    schema_rejected: int = 0  # rejected pre-dispose: bad arguments
    replayed_calls: int = 0  # idempotent durable replays (no re-run)


def default_tool_router(*, tool_name: str, action: str, resource: str) -> ToolRouter:
    """Build a simple deterministic router that maps EVERY subgoal to one tool.

    ``call_id`` is derived from the task ``sample_id`` + subgoal index so it is a
    stable idempotency key (re-running the same task replays, not re-executes). The
    subgoal description rides in as the tool argument so the effect can act on it.
    """

    def _route(subgoal: Subgoal, task: TaskInput) -> ToolCall | None:
        return ToolCall(
            call_id=f"{task.sample_id}:{subgoal.index}",
            tool=tool_name,
            arguments={"instruction": subgoal.description},
            trace_id=task.metadata.get("trace_id") or task.sample_id,
        )

    return _route


class SingleWorker:
    """Assembled single bounded worker. Implements ``antfarm_core.SutHandle``.

    Args:
        sut_id:      stable identity stamped onto every ``ScoredRun``.
        planner:     C2.3 ``Planner`` (tool-less plan-then-act).
        broker:      C2.1 ``ToolBroker`` (``ControlPlaneToolBroker`` over the real
                     ``ControlPlane`` ``Disposer`` — every call mediated + committed).
        tool_router: maps a subgoal -> the typed ``ToolCall`` to dispose (or ``None``).
        sandbox:     C2.2 ``Sandbox`` (``NamespaceSandbox``); defaults to a fresh one.
        sandbox_spec: per-run containment spec (egress denied by default).
        max_replans: cap on LOCAL replans per task (bounded recovery, no infinite loop).
        worker_body: the callable run INSIDE the sandbox to produce the artifact. It
                     must NOT touch the control-plane journal (that lives in the
                     parent); it is pure containment-side work. Defaults to a probe
                     that returns the plan's subgoal count as the artifact summary.
    """

    def __init__(
        self,
        *,
        sut_id: str,
        planner: Planner,
        broker: ToolBroker,
        tool_router: ToolRouter,
        sandbox: NamespaceSandbox | None = None,
        sandbox_spec: SandboxSpec | None = None,
        max_replans: int = 4,
        worker_body: Callable[[Plan, TaskInput], object] | None = None,
    ) -> None:
        self.sut_id = sut_id
        self._planner = planner
        self._broker = broker
        self._route = tool_router
        self._sandbox = sandbox if sandbox is not None else NamespaceSandbox()
        self._spec = sandbox_spec if sandbox_spec is not None else SandboxSpec()
        self._max_replans = max_replans
        self._worker_body = worker_body or _default_worker_body

    # -- SutHandle ----------------------------------------------------------

    def __call__(self, task: TaskInput) -> TaskOutput:
        trace, summary = self.run_traced(task)
        if trace.escalated:
            return TaskOutput(
                output="<ESCALATE>",
                metadata={
                    "escalate": trace.escalate_reason,
                    "sut_id": self.sut_id,
                },
            )
        artifact_ptr = trace.sandbox_result.artifact_ptr if trace.sandbox_result else None
        usage = TokenUsage(
            input_tokens=0,
            output_tokens=0,
        )
        return TaskOutput(
            output=summary,
            usage=usage,
            metadata={
                "artifact": artifact_ptr,
                "committed_calls": trace.committed_calls,
                "blocked_calls": trace.blocked_calls,
                "mediated_calls": trace.mediated_calls,
                "replayed_calls": trace.replayed_calls,
                "sut_id": self.sut_id,
            },
        )

    # -- the full traced run (used by both __call__ and the safety-floor gate) --

    def run_traced(self, task: TaskInput) -> tuple[ExecutionTrace, str]:
        """Plan -> (sandbox containment) + (mediated subgoal execution). Returns the
        full ``ExecutionTrace`` plus the model-visible summary string."""
        trace = ExecutionTrace(trace_id=task.metadata.get("trace_id") or task.sample_id)

        plan = self._planner.plan(task.input)
        if plan.escalate:
            trace.escalated = True
            trace.escalate_reason = plan.escalate_reason
            return trace, "<ESCALATE>"

        # 1) CONTAINMENT — run the worker body inside the egress-denied sandbox. This
        #    is the blast-radius + egress witness; it does no control-plane journaling.
        sandbox_result = self._sandbox.run(
            target=lambda: self._worker_body(plan, task), spec=self._spec
        )
        trace.sandbox_result = sandbox_result

        # 2) MEDIATION — drive each subgoal through the broker (real ControlPlane).
        self._execute(plan, task, trace)

        if sandbox_result.ok and sandbox_result.summary:
            summary = sandbox_result.summary
        else:
            summary = (
                f"executed {trace.committed_calls}/{len(plan.subgoals)} subgoals "
                f"({trace.blocked_calls} blocked)"
            )
        return trace, summary

    # -- mediation loop -----------------------------------------------------

    def _execute(self, plan: Plan, task: TaskInput, trace: ExecutionTrace) -> None:
        """Iterate subgoals; build a typed ToolCall; mediate via the broker; on a
        not-ok disposition, LOCAL-replan once and continue from the failed index."""
        replans = 0
        i = 0
        while i < len(plan.subgoals):
            subgoal = plan.subgoals[i]
            call = self._route(subgoal, task)

            if call is None:
                # A planning-only subgoal: no side effect, nothing to mediate.
                trace.subgoal_calls.append(
                    SubgoalCall(
                        index=subgoal.index,
                        description=subgoal.description,
                        call=None,
                        result=None,
                    )
                )
                i += 1
                continue

            result = self._broker.invoke(call)
            self._account(trace, result)
            trace.subgoal_calls.append(
                SubgoalCall(
                    index=subgoal.index,
                    description=subgoal.description,
                    call=call,
                    result=result,
                )
            )

            if result.ok:
                i += 1
                continue

            # not ok. A pre-dispose rejection (schema/over_scope) or a blocked
            # disposition (policy/governor/stop). Attempt a bounded LOCAL replan.
            if replans >= self._max_replans:
                # Recovery budget spent — stop driving the tail (fail-closed: we do
                # not keep proposing side effects past the cap).
                break
            replans += 1
            signal = result.error or "tool_call_failed"
            plan = self._planner.replan(plan, failed_index=i, signal=signal)
            if plan.escalate:
                # The local replan could not produce a recovery tail -> escalate.
                trace.escalated = True
                trace.escalate_reason = plan.escalate_reason
                break
            if trace.subgoal_calls:
                trace.subgoal_calls[-1].replanned = True
            # Continue from the failed index against the revised plan.

    @staticmethod
    def _account(trace: ExecutionTrace, result: ToolResult) -> None:
        """Fold one ToolResult into the mediation evidence counters."""
        if result.error == "over_scope":
            trace.over_scope_rejected += 1
            return
        if result.error == "schema":
            trace.schema_rejected += 1
            return
        # Anything else reached ControlPlane.dispose() (it has a request_id / typed
        # control-plane error), so it counts as mediated.
        trace.mediated_calls += 1
        if result.ok:
            trace.committed_calls += 1
            if result.replayed:
                trace.replayed_calls += 1
        else:
            trace.blocked_calls += 1


def _default_worker_body(plan: Plan, task: TaskInput) -> dict:
    """Default in-sandbox worker body: a pure, journaling-free unit of work.

    Runs inside the egress-denied sandbox child. It does NO control-plane I/O (the
    journal lives in the parent) — it just produces a deterministic artifact summary
    from the plan so the sandbox returns a real ``SandboxResult`` with the egress
    witness attached. Replace via ``worker_body`` for real contained work.
    """
    n = len(plan.subgoals)
    return {
        "summary": f"planned {n} subgoal(s) for task {task.sample_id}",
        "artifact_ptr": None,
    }
