from copy import deepcopy

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from services.plan_approval import new_identity, validate_identity


def test_identity_is_content_bound_and_each_plan_attempt_is_unique():
    plan = {"objectives": ["learn"], "outline": []}
    first, second = new_identity(plan), new_identity(deepcopy(plan))
    assert first["plan_digest"] == second["plan_digest"]
    assert first["approval_id"] != second["approval_id"]
    validate_identity(plan, first)
    with pytest.raises(ValueError, match="STALE"):
        validate_identity({**plan, "outline": ["changed"]}, first)
    with pytest.raises(ValueError, match="LEGACY"):
        validate_identity(plan, None)


@pytest.mark.asyncio
async def test_graph_reenters_approval_without_reentering_planner(monkeypatch):
    from agents import graph as module

    calls, observed = [], []

    async def planner(state):
        calls.append("planner")
        plan = {"objectives": ["learn"], "outline": []}
        return {"teaching_plan": plan, "plan_approval": new_identity(plan)}

    async def knowledge(state):
        observed.append(deepcopy(state["teaching_plan"]))
        return {}

    async def noop(state):
        return {}

    monkeypatch.setattr(module, "_planner_node", planner)
    monkeypatch.setattr(module, "_knowledge_node", knowledge)
    monkeypatch.setattr(module, "_coder_node", noop)
    monkeypatch.setattr(module, "_quality_node", noop)
    monkeypatch.setattr(module, "_modules_node", noop)
    graph = module.build_graph(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "approval-split"}}
    await graph.ainvoke({"approval_mode": True, "selected_modules": ["frames"]}, config)
    saved = await graph.aget_state(config)
    assert saved.next == ("approval",)
    assert not observed
    payload = saved.tasks[0].interrupts[0].value
    result = await graph.ainvoke(Command(resume={**saved.values["plan_approval"], "action": "approve"}), config)
    assert calls == ["planner"]
    assert observed == [payload["teaching_plan"]]
    assert result["teaching_plan"] == payload["teaching_plan"]
