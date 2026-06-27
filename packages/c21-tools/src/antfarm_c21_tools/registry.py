"""C2.1 tool registry — the typed catalogue of tools a worker may call.

A :class:`ToolRegistry` binds each declared :class:`~antfarm_core.ToolSpec` (its name,
JSON-Schema ``parameters``, and the policy ids ``action``/``resource``) to a concrete
Python callable. It is the broker's source of truth for two of the three fail-closed
gates that precede any effect:

* **schema** — ``validate(call)`` checks ``call.arguments`` against the tool's JSON
  Schema using the REAL Inspect AI validator (``validate_tool_input`` over a
  ``ToolParams`` built from the spec schema), so the worker speaks exactly the typed
  contract Inspect would enforce for a native tool.
* **over-scope** — a call naming a tool that is not registered (not granted to this
  worker) is over-scope; the registry reports it so the broker can fail closed before
  building any ActionRequest.

The registry holds NO control-plane wiring — it only knows tools and their schemas.
Mediation/commit is the broker's job (``broker.py``); the planner holds neither.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from antfarm_core import ToolBroker, ToolCall, ToolSpec

# Real Inspect AI tool machinery: the same JSON-Schema validator Inspect runs on a
# native tool call, plus ToolParams (its typed parameter object) and ToolDef (the
# adapter that turns a (spec, callable) into something Inspect can dispatch).
from inspect_ai.model._call_tools import validate_tool_input
from inspect_ai.tool import ToolDef, ToolError
from inspect_ai.tool._tool_params import ToolParams

__all__ = ["ToolRegistry", "RegisteredTool", "ValidationOutcome"]


@dataclass(frozen=True)
class RegisteredTool:
    """A declared tool bound to the Python callable that performs it."""

    spec: ToolSpec
    fn: Callable[..., Any]


@dataclass(frozen=True)
class ValidationOutcome:
    """The result of validating one :class:`ToolCall` against the registry.

    Exactly one of the failure flags is set on a failure; ``ok`` is True only when the
    tool is granted AND its arguments satisfy the schema.
    """

    ok: bool
    over_scope: bool = False
    schema_error: str | None = None

    @property
    def error(self) -> str | None:
        """The typed, model-visible reason, matching ``ToolResult.error`` conventions."""
        if self.over_scope:
            return "over_scope"
        if self.schema_error is not None:
            return "schema"
        return None


def _tool_params(spec: ToolSpec) -> ToolParams:
    """Build Inspect's ``ToolParams`` from a spec's JSON-Schema ``parameters`` dict.

    A bare/empty schema validates anything (an object with no declared properties);
    we default ``additionalProperties`` permissively in that case so a zero-arg tool
    isn't accidentally locked down, while an explicit schema is honored verbatim.
    """
    schema = dict(spec.parameters or {})
    schema.setdefault("type", "object")
    if not schema.get("properties") and "additionalProperties" not in schema:
        # No declared shape -> don't impose Inspect's default closed-world.
        schema["additionalProperties"] = True
    return ToolParams(**schema)


class ToolRegistry:
    """Holds ``{name -> (ToolSpec, callable)}`` and validates calls against it.

    The registry is the granted tool-set: a tool is "granted" iff it was registered.
    """

    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    # -- registration -------------------------------------------------------

    def register(self, spec: ToolSpec, fn: Callable[..., Any]) -> None:
        """Bind ``spec`` to ``fn``. Re-registering a name replaces it."""
        if not callable(fn):
            raise TypeError(f"tool {spec.name!r} callable is not callable: {fn!r}")
        self._tools[spec.name] = RegisteredTool(spec=spec, fn=fn)

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    def __len__(self) -> int:
        return len(self._tools)

    def names(self) -> list[str]:
        return list(self._tools)

    def get(self, name: str) -> RegisteredTool | None:
        return self._tools.get(name)

    def spec(self, name: str) -> ToolSpec | None:
        tool = self._tools.get(name)
        return tool.spec if tool is not None else None

    # -- validation ---------------------------------------------------------

    def validate(self, call: ToolCall) -> ValidationOutcome:
        """Validate one :class:`ToolCall`.

        Order is fail-closed: an unknown tool is **over-scope** (we cannot even know
        its schema, so it can never be argued safe); a known tool with malformed
        arguments is a **schema** failure. A clean call yields ``ok=True``.
        """
        tool = self._tools.get(call.tool)
        if tool is None:
            return ValidationOutcome(ok=False, over_scope=True)

        # REAL Inspect validation: Draft7 JSON-Schema over the spec's ToolParams.
        error = validate_tool_input(call.arguments, _tool_params(tool.spec))
        if error is not None:
            return ValidationOutcome(ok=False, schema_error=error)

        return ValidationOutcome(ok=True)

    # -- mediated Inspect adapter ------------------------------------------

    def as_inspect_tools(self, broker: ToolBroker) -> list[ToolDef]:
        """Adapt every registered tool to an Inspect ``ToolDef`` whose execution is
        routed through ``broker`` — and thus the control-plane chokepoint
        (schema-validated, scope-checked, policy-mediated, committed-once).

        A ``broker`` is **required**: the registry never hands a raw, unmediated
        callable to an Inspect solver loop, so the "every tool call is mediated"
        invariant holds even on the Inspect-native path.
        """
        return [
            ToolDef(
                tool=_mediated_tool_fn(broker, tool.spec.name),
                name=tool.spec.name,
                description=tool.spec.description,
                parameters=_tool_params(tool.spec),
            )
            for tool in self._tools.values()
        ]


def _mediated_tool_fn(broker: ToolBroker, name: str) -> Callable[..., Any]:
    """An async Inspect tool callable that routes through ``broker.invoke`` so the
    effect runs only after the control plane disposes the call. A blocked/failed
    disposition surfaces to the model as a typed ``ToolError`` (never a silent pass)."""

    async def _fn(**kwargs: Any) -> Any:
        call = ToolCall(call_id=f"inspect-{name}-{uuid.uuid4().hex}", tool=name, arguments=kwargs)
        result = broker.invoke(call)
        if not result.ok:
            raise ToolError(result.error or "blocked")
        return result.content

    _fn.__name__ = name
    return _fn
