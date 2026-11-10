from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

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
    result = await graph.ainvoke(Command(resume={**saved.values["plan_approval"], "action": "approve", "modules": ["cards"]}), config)
    assert calls == ["planner"]
    assert observed == [payload["teaching_plan"]]
    assert result["teaching_plan"] == payload["teaching_plan"]
    assert result["selected_modules"] == ["cards"]


@pytest.mark.asyncio
async def test_decision_receipt_is_idempotent_and_conflicts_fail(monkeypatch):
    from fastapi import HTTPException

    from api.generate import _record_plan_decision
    from schema.project import ApprovePlanRequest, RejectPlanRequest

    plan = {"objectives": ["learn"]}
    identity = new_identity(plan)
    project = SimpleNamespace(dsl_snapshot={"teaching_plan": plan, "plan_approval": identity, "approval_pending": True}, status="planning")
    db = SimpleNamespace(get=AsyncMock(return_value=project), flush=AsyncMock())
    intr = SimpleNamespace(value={"teaching_plan": plan, **identity})
    checkpoint = SimpleNamespace(tasks=[SimpleNamespace(interrupts=[intr])])
    graph = SimpleNamespace(aget_state=AsyncMock(return_value=checkpoint))
    monkeypatch.setattr("api.generate.ensure_project_access", MagicMock())
    monkeypatch.setattr("services.generate_service._get_graph", AsyncMock(return_value=graph))
    monkeypatch.setattr("services.generate_service._project_thread_config", AsyncMock(return_value={}))
    body = ApprovePlanRequest(approval_id=identity["approval_id"], plan_digest=identity["plan_digest"], modules=["frames"])
    pid = "11111111-1111-1111-1111-111111111111"
    first = await _record_plan_decision(pid, body, "approve", db, object())
    second = await _record_plan_decision(pid, body, "approve", db, object())
    assert first == second
    graph.aget_state.assert_awaited_once()
    with pytest.raises(HTTPException) as conflict:
        await _record_plan_decision(pid, RejectPlanRequest(approval_id=identity["approval_id"],
                                  plan_digest=identity["plan_digest"]), "reject", db, object())
    assert conflict.value.status_code == 409
    db.get.assert_awaited_with(__import__("db.models", fromlist=["Project"]).Project,
                              __import__("uuid").UUID(pid), with_for_update=True)


@pytest.mark.asyncio
async def test_actual_planner_and_scope_review_are_not_repeated_on_resume(monkeypatch):
    from agents import graph as module

    llm = AsyncMock(side_effect=controlled_planner_responses())
    monkeypatch.setattr("agents.nodes.call_llm_structured", llm)
    monkeypatch.setattr(module, "_planner_node", None)
    received = []

    async def knowledge(state):
        received.append(deepcopy(state["teaching_plan"]))
        return {}

    async def modules(state):
        return {}

    monkeypatch.setattr(module, "_knowledge_node", knowledge)
    monkeypatch.setattr(module, "_modules_node", modules)
    graph = module.build_graph(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "actual-planner-approval"}}
    await graph.ainvoke({"user_input": "learn", "approval_mode": True, "selected_modules": ["frames"]}, config)
    saved = await graph.aget_state(config)
    assert saved.next == ("approval",), saved.values
    assert llm.await_count == 2  # One planning call and one actual scope-review call.
    shown = deepcopy(saved.tasks[0].interrupts[0].value["teaching_plan"])
    await graph.ainvoke(Command(resume={**saved.values["plan_approval"], "action": "approve"}), config)
    assert llm.await_count == 2
    assert received == [shown]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure,status", [("legacy", 409), ("changed", 409), ("unknown", 409),
                                           ("unavailable", 503), ("cross_account", 403)])
async def test_approval_preflight_fails_before_recording_a_decision(monkeypatch, failure, status):
    from fastapi import HTTPException

    from api.generate import _record_plan_decision
    from schema.project import ApprovePlanRequest

    plan = {"objectives": ["learn"]}
    identity = new_identity(plan)
    project = SimpleNamespace(dsl_snapshot={"teaching_plan": plan, "plan_approval": identity, "approval_pending": True}, status="planning")
    body = ApprovePlanRequest(approval_id=identity["approval_id"], plan_digest=identity["plan_digest"])
    if failure == "legacy":
        project.dsl_snapshot.pop("plan_approval")
    elif failure == "changed":
        project.dsl_snapshot["teaching_plan"] = {"objectives": ["changed"]}
    elif failure == "unknown":
        body.approval_id = "unknown"
    db = SimpleNamespace(get=AsyncMock(return_value=project), flush=AsyncMock())
    access = MagicMock(side_effect=HTTPException(403, "Forbidden") if failure == "cross_account" else None)
    monkeypatch.setattr("api.generate.ensure_project_access", access)
    graph = SimpleNamespace(aget_state=AsyncMock(side_effect=RuntimeError("Unavailable")))
    monkeypatch.setattr("services.generate_service._get_graph", AsyncMock(return_value=graph))
    monkeypatch.setattr("services.generate_service._project_thread_config", AsyncMock(return_value={}))
    with pytest.raises(HTTPException) as caught:
        await _record_plan_decision("11111111-1111-1111-1111-111111111111", body, "approve", db, object())
    assert caught.value.status_code == status
    assert "approval_decision" not in project.dsl_snapshot
    db.flush.assert_not_awaited()


def controlled_planner_responses():
    return [
        {"objectives": ["learn"], "outline": [], "suggested_parameters": [],
         "query_goals": [{"description": "learn", "kind": "material", "scope": "requested",
                          "requirements": [{"question": "learn", "task_quote": "learn"}],
                          "premises": [], "queries": ["learn"]}]},
        {"plan_verdict": "supported", "reason": "Controlled scope review", "missing_requirements": [], "components": [
            {"component_id": "g1.c1", "verdict": "supported", "reason": "Explicit request",
             "scope_kind": "teaching_content", "task_relation": "explicit", "teacher_quote": "learn", "necessity": ""}]},
    ]

@pytest.mark.asyncio
async def test_rejection_replans_once_with_new_identity_then_stops_at_limit(monkeypatch):
    from agents import graph as module

    calls = []
    async def planner(state):
        calls.append("planner")
        plan = {"objectives": [f"revision-{len(calls)}"]}
        return {"teaching_plan": plan, "plan_approval": new_identity(plan), "plan_rejected": False}
    monkeypatch.setattr(module, "_planner_node", planner)
    monkeypatch.setattr(module, "get_settings", lambda: SimpleNamespace(max_replan_cycles=1))
    knowledge = AsyncMock(return_value={})
    monkeypatch.setattr(module, "_knowledge_node", knowledge)
    graph = module.build_graph(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "bounded-rejection"}}
    await graph.ainvoke({"approval_mode": True, "replan_count": 0}, config)
    first = await graph.aget_state(config)
    await graph.ainvoke(Command(resume={**first.values["plan_approval"], "action": "reject", "feedback": "revise"}), config)
    second = await graph.aget_state(config)
    assert second.next == ("approval",)
    assert first.values["plan_approval"]["approval_id"] != second.values["plan_approval"]["approval_id"]
    await graph.ainvoke(Command(resume={**second.values["plan_approval"], "action": "reject"}), config)
    assert (await graph.aget_state(config)).next == ()
    assert calls == ["planner", "planner"]
    knowledge.assert_not_awaited()
