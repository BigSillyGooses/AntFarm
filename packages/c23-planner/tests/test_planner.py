"""Offline/unit tests for C2.3 — the plan-then-act tool-less planner.

Covers: deterministic decomposition (fixture), LOCAL replan (prefix preserved),
escalation on undecomposable goals, and the tool-less invariant (no tool/sandbox/
broker/model attribute or capability — AST + attribute checks).
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import antfarm_c23_planner.planner as planner_mod
import pytest
from antfarm_c23_planner import PlanThenActPlanner, default_decompose
from antfarm_c23_planner.contract import PlanThenActPlanner as ContractPlanner
from antfarm_core.worker import Plan, Planner, Subgoal

# --- decomposition ------------------------------------------------------------


@pytest.fixture
def planner() -> PlanThenActPlanner:
    return PlanThenActPlanner()


def test_contract_reexports_same_class() -> None:
    assert ContractPlanner is PlanThenActPlanner


def test_satisfies_core_planner_protocol(planner: PlanThenActPlanner) -> None:
    # runtime_checkable Protocol: plan() + replan() present.
    assert isinstance(planner, Planner)


def test_decomposition_structured_goal_ordered_non_overlapping(
    planner: PlanThenActPlanner,
) -> None:
    goal = (
        "1. Clone the repo. "
        "2. Run the test suite. "
        "3. Fix the failing test; "
        "4. Open a pull request."
    )
    plan = planner.plan(goal)

    assert plan.escalate is False
    assert plan.goal == goal
    descriptions = [s.description for s in plan.subgoals]
    assert descriptions == [
        "Clone the repo",
        "Run the test suite",
        "Fix the failing test",
        "Open a pull request",
    ]
    # Ordered, contiguous, zero-based indices.
    assert [s.index for s in plan.subgoals] == [0, 1, 2, 3]
    # Non-overlapping: every description distinct.
    assert len(descriptions) == len(set(descriptions))
    assert all(s.done is False for s in plan.subgoals)


def test_decomposition_imperative_clauses_via_connectives(
    planner: PlanThenActPlanner,
) -> None:
    goal = "Download the dataset then clean it and then train the model"
    plan = planner.plan(goal)
    assert plan.escalate is False
    assert [s.description for s in plan.subgoals] == [
        "Download the dataset",
        "clean it",
        "train the model",
    ]


def test_decomposition_is_deterministic(planner: PlanThenActPlanner) -> None:
    goal = "Build the image; push it; deploy it"
    first = planner.plan(goal).model_dump()
    second = PlanThenActPlanner().plan(goal).model_dump()
    assert first == second


def test_decomposition_drops_duplicate_clauses(planner: PlanThenActPlanner) -> None:
    goal = "Run lint; run lint; ship"
    descriptions = [s.description for s in planner.plan(goal).subgoals]
    assert descriptions == ["Run lint", "ship"]


def test_single_clause_goal_is_one_subgoal(planner: PlanThenActPlanner) -> None:
    plan = planner.plan("Summarize the quarterly report")
    assert plan.escalate is False
    assert len(plan.subgoals) == 1
    assert plan.subgoals[0].description == "Summarize the quarterly report"


# --- local replan -------------------------------------------------------------


def test_local_replan_preserves_prefix_and_revises_tail(
    planner: PlanThenActPlanner,
) -> None:
    plan = planner.plan("1. A. 2. B. 3. C. 4. D.")
    # Mark the preserved prefix done, mimicking executor progress.
    for s in plan.subgoals[:2]:
        s.done = True
    original_prefix = [s.model_copy(deep=True) for s in plan.subgoals[:2]]

    revised = planner.replan(plan, failed_index=2, signal="rollback; reapply C")

    # Prefix [0..1] preserved EXACTLY (description, index, done all unchanged).
    assert revised.subgoals[:2] == original_prefix
    assert all(s.done is True for s in revised.subgoals[:2])

    # Tail from index 2 rebuilt from the signal, re-indexed contiguously.
    tail = revised.subgoals[2:]
    assert [s.description for s in tail] == ["rollback", "reapply C"]
    assert [s.index for s in tail] == [2, 3]
    assert all(s.done is False for s in tail)


def test_local_replan_not_global_replan(planner: PlanThenActPlanner) -> None:
    # The original tail (C, D) must NOT survive a replan at index 2.
    plan = planner.plan("1. A. 2. B. 3. C. 4. D.")
    revised = planner.replan(plan, failed_index=2, signal="recover")
    descs = [s.description for s in revised.subgoals]
    assert descs[:2] == ["A", "B"]
    assert "C" not in descs and "D" not in descs


def test_replan_without_actionable_signal_retries_failed_subgoal(
    planner: PlanThenActPlanner,
) -> None:
    plan = planner.plan("1. A. 2. B. 3. C.")
    revised = planner.replan(plan, failed_index=1, signal="")
    assert [s.description for s in revised.subgoals[:1]] == ["A"]
    assert revised.subgoals[1].description == "retry: B"
    assert revised.subgoals[1].index == 1


def test_replan_out_of_range_raises(planner: PlanThenActPlanner) -> None:
    plan = planner.plan("1. A. 2. B.")
    with pytest.raises(IndexError):
        planner.replan(plan, failed_index=99, signal="x")
    with pytest.raises(IndexError):
        planner.replan(plan, failed_index=-1, signal="x")


# --- escalation ---------------------------------------------------------------


@pytest.mark.parametrize("goal", ["", "   ", "\n\t ", "!!!", "...", "---"])
def test_undecomposable_goal_escalates(
    planner: PlanThenActPlanner, goal: str
) -> None:
    plan = planner.plan(goal)
    assert plan.escalate is True
    assert plan.escalate_reason
    assert plan.subgoals == []


def test_injected_decompose_returning_empty_escalates() -> None:
    p = PlanThenActPlanner(decompose=lambda g: [])
    plan = p.plan("anything at all")
    assert plan.escalate is True
    assert plan.escalate_reason


def test_injected_decompose_strategy_used() -> None:
    # Injection seam: a custom (stand-in for model-backed) strategy is honored,
    # proving no model dep is needed in this package.
    p = PlanThenActPlanner(decompose=lambda g: ["step one", "step two"])
    plan = p.plan("opaque goal")
    assert [s.description for s in plan.subgoals] == ["step one", "step two"]
    assert plan.escalate is False


def test_default_decompose_exported_and_pure() -> None:
    assert default_decompose("a; b") == ["a", "b"]
    assert default_decompose("") == []
    assert default_decompose(None) == []


# --- tool-less invariant ------------------------------------------------------


def test_planner_has_no_tool_sandbox_broker_model_attributes() -> None:
    p = PlanThenActPlanner()
    forbidden = (
        "tool",
        "tools",
        "sandbox",
        "broker",
        "model",
        "client",
        "llm",
        "anthropic",
        "invoke",
        "run",
        "dispose",
    )
    # Instance + class surface: no capability attribute named like a tool/sandbox/etc.
    surface = set(dir(p)) | set(vars(type(p)))
    for name in surface:
        lname = name.lower()
        if name.startswith("__"):
            continue
        for bad in forbidden:
            assert bad not in lname, f"tool-less invariant violated: attribute {name!r}"

    # Instance __dict__ holds ONLY the injected pure strategy callable.
    assert set(vars(p)) == {"_decompose"}
    assert callable(vars(p)["_decompose"])


def test_planner_module_imports_only_core_and_stdlib() -> None:
    # AST check: the src module must not import any antfarm sibling package, nor any
    # tool/sandbox/broker/model library.
    src = Path(planner_mod.__file__).read_text()
    tree = ast.parse(src)
    imported_roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported_roots.add(node.module.split(".")[0])

    # Only antfarm_core among the antfarm family.
    antfarm_imports = {r for r in imported_roots if r.startswith("antfarm")}
    assert antfarm_imports == {"antfarm_core"}, antfarm_imports

    forbidden_libs = {
        "antfarm_c21_tools",
        "antfarm_c22_sandbox",
        "anthropic",
        "inspect_ai",
        "ctypes",
        "psutil",
    }
    assert not (imported_roots & forbidden_libs), imported_roots & forbidden_libs


def test_class_source_mentions_no_tool_machinery() -> None:
    # The class body must not reference tool/sandbox/broker/model machinery at all.
    source = inspect.getsource(PlanThenActPlanner).lower()
    for bad in ("toolcall", "toolspec", "sandbox", "broker", "anthropic", "inspect_ai"):
        assert bad not in source, f"class references forbidden machinery: {bad}"


# Sanity: Plan/Subgoal are the real core contract types.
def test_returns_core_contract_types(planner: PlanThenActPlanner) -> None:
    plan = planner.plan("do a; do b")
    assert isinstance(plan, Plan)
    assert all(isinstance(s, Subgoal) for s in plan.subgoals)
