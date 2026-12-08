"""Offline policy and tool-boundary checks; never contact a model provider."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from services.evidence_retrieval import EvidenceRetrievalSession
from services.query_plan import build_query_plan
from services.tool_runtime import RetrieveEvidenceArgs, build_evidence_registry


def plan(count=1, components=1, kind="material"):
    return build_query_plan([{
        "description": f"goal {i}", "kind": kind,
        "requirements": [f"requirement {i}/{j}" for j in range(components)],
        "premises": [], "queries": [f"query {i}"],
    } for i in range(count)], "Dijkstra")


def session(**kwargs):
    return EvidenceRetrievalSession(topic="Dijkstra", plan=plan(**kwargs),
        project_id="project", owner_id="owner",
        constraints={"knowledge_scope": "selected_materials"})


def source(n):
    return {"source_key": "book", "source_id": "book", "version": "v1",
        "chunk_id": str(n), "content": f"evidence {n}", "locator": f"page:{n}"}


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_web,owned,matching,expected_seed", [
    (True, True, True, True), (False, True, True, False),
    (True, False, True, False), (True, True, False, False)])
async def test_module_retry_preserves_only_owned_web_facts_for_unchanged_plan(allow_web, owned, matching, expected_seed):
    from copy import deepcopy

    from services.evidence_workflow import run_evidence_workflow
    from services.teaching_evidence import build_pack
    from services.web_retrieval import snapshot_sources

    query = plan(components=2)
    sources = snapshot_sources({"url": "https://example.edu/dijkstra", "raw_content":
        "Dijkstra requires non-negative edge weights. " * 5}, "2026-12-08T00:00:00Z")
    pack = build_pack([{"statement": "Dijkstra 要求非负边权", "premises": [], "goal_ids": ["g1"],
                       "component_ids": ["g1.c1"], "evidence_refs": [{"tag": "E1", "quote": sources[0]["content"]}]}],
                      sources, {"query_plan": query})
    current = deepcopy(query)
    if not matching:
        current = plan(components=3)
    state = {"project_id": "597ee412-23ef-457d-a41c-fb014da664d9", "user_input": "Dijkstra", "workflow_entry": "knowledge",
             "enable_retrieval": True, "constraints": {"allow_web_search": allow_web},
             "knowledge_graph": {"teaching_evidence_pack": pack, "sources": sources}}
    with (patch("services.evidence_workflow.resolve_project_owner", AsyncMock(return_value="owner")),
          patch("services.web_retrieval.cached_snapshots", AsyncMock(return_value=sources if owned else [])),
          patch.object(EvidenceRetrievalSession, "retrieve", AsyncMock(return_value={"status": "no_evidence", "sources": []})) as retrieve):
        _, session, retrieval, _ = await run_evidence_workflow(state, {"query_plan": current})
    assert bool(retrieval.get("accepted_fact_seed")) is expected_seed
    if expected_seed:
        assert retrieval["accepted_fact_seed"]["facts"] == pack["facts"]
        assert session.direct_enhanced and retrieve.await_count == 0
    else:
        assert retrieve.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("count,components,expected", [(1, 1, "basic"), (2, 1, "agentic"), (1, 2, "agentic")])
async def test_routing(count, components, expected):
    s = session(count=count, components=components)
    with patch.object(s, "_basic", AsyncMock(return_value={"status": "ok", "sources": [source(1)]})) as basic, \
         patch.object(s, "_enhanced", AsyncMock(return_value={"status": "ok", "sources": [source(2)]})) as enhanced, \
         patch("services.gap_retrieval.assess_evidence", AsyncMock(return_value={"missing_component_ids": [], "conflicting_component_ids": []})):
        result = await s.retrieve("Dijkstra")
    assert result["strategy"] == expected
    assert basic.await_count == (expected == "basic")
    assert enhanced.await_count == (expected == "agentic")


@pytest.mark.asyncio
async def test_no_material_goal_does_not_search():
    s = session(kind="simulation")
    with patch.object(s, "_basic", AsyncMock()) as basic, patch.object(s, "_enhanced", AsyncMock()) as enhanced:
        assert (await s.retrieve("Dijkstra"))["status"] == "not_required"
    basic.assert_not_awaited()
    enhanced.assert_not_awaited()


@pytest.mark.asyncio
async def test_empty_basic_upgrades_once_and_cache_serializes_concurrency():
    s = session()
    with patch.object(s, "_basic", AsyncMock(return_value={"status": "no_evidence", "sources": []})) as basic, \
         patch.object(s, "_enhanced", AsyncMock(return_value={"status": "ok", "sources": [source(1)]})) as enhanced:
        results = await asyncio.gather(s.retrieve("Dijkstra"), s.retrieve("Dijkstra"))
        assert results[0] == results[1]
        assert s.upgraded
        assert (await s.repair(s.plan, ["g1"]))["stop_reason"] == "retrieval_limit"
    basic.assert_awaited_once()
    enhanced.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["unavailable", "budget_exceeded", "invalid_query_plan"])
async def test_failure_is_not_missing_evidence(status):
    s = session()
    with patch.object(s, "_basic", AsyncMock(return_value={"status": status, "sources": []})), \
         patch.object(s, "_enhanced", AsyncMock()) as enhanced:
        assert (await s.retrieve("Dijkstra"))["status"] == status
    enhanced.assert_not_awaited()


@pytest.mark.asyncio
async def test_assessment_failure_does_not_upgrade():
    s = session()
    with patch.object(s, "_basic", AsyncMock(return_value={"status": "ok", "sources": [source(1)]})), \
         patch("services.gap_retrieval.assess_evidence", AsyncMock(side_effect=ValueError("bad assessment"))), \
         patch.object(s, "_enhanced", AsyncMock()) as enhanced:
        assert (await s.retrieve("Dijkstra"))["status"] == "assessment_unavailable"
    enhanced.assert_not_awaited()


@pytest.mark.asyncio
async def test_multiple_calls_merge_full_evidence():
    s = session(count=2, components=2)
    with patch.object(s, "_enhanced", AsyncMock(side_effect=[
        {"status": "ok", "sources": [source(1)]}, {"status": "ok", "sources": [source(2)]}])):
        await s.retrieve("first", ["g1"])
        result = await s.retrieve("second", ["g1", "g2"])
    assert {r["chunk_id"] for r in result["sources"]} == {"1", "2"}


@pytest.mark.asyncio
async def test_initial_case_ranking_accumulates_goals_but_never_upgrades_old_ranks():
    s = session(count=2)
    results = [{"status": "ok", "sources": [source(n)],
                "trace": {"ranked_chunks": [source(n)], "candidate_chunks": [source(n)]}}
               for n in (1, 2, 3)]
    with patch.object(s, "_basic", AsyncMock(side_effect=results)), \
         patch("services.gap_retrieval.assess_evidence", AsyncMock(return_value={
             "missing_component_ids": [], "conflicting_component_ids": []})):
        await s.retrieve("first", ["g1"])
        await s.retrieve("second", ["g2"])
        result = await s.retrieve("another phrasing", ["g1"])
    assert [r["chunk_id"] for r in result["trace"]["case_ranked_chunks"]] == ["1", "2"]
    assert {r["chunk_id"] for r in result["sources"]} == {"1", "2", "3"}
    assert result["trace"]["case_ranking_protocol"] == "case_round_robin_top5_before_expansion_v1"


@pytest.mark.asyncio
async def test_upgrade_does_not_replace_empty_initial_ranking():
    s = session()
    with patch.object(s, "_basic", AsyncMock(return_value={"status": "no_evidence", "sources": [],
              "trace": {"ranked_chunks": [], "candidate_chunks": []}})), \
         patch.object(s, "_enhanced", AsyncMock(return_value={"status": "ok", "sources": [source(1)],
              "trace": {"ranked_chunks": [source(1)]}})):
        result = await s.retrieve("Dijkstra")
    assert result["sources"]
    assert result["trace"]["case_ranked_chunks"] == []


def test_model_cannot_supply_authority_or_strategy():
    for key in ("owner_id", "project_id", "strategy", "allow_web_search", "budget"):
        with pytest.raises(ValidationError):
            RetrieveEvidenceArgs.model_validate({"query": "Dijkstra", key: "anything"})


def test_scope_crops_registry():
    strict = build_evidence_registry(selected_only=True, allow_material=True)
    assert strict.get("retrieve_evidence")
    assert strict.get("knowledge_search") is None
    assert strict.get("material_lookup") is None
    assert strict.get("get_project_context")


@pytest.mark.asyncio
async def test_unknown_goal_rejected_before_backend():
    s = session()
    with patch.object(s, "_basic", AsyncMock()) as basic:
        with pytest.raises(ValueError, match="unknown_retrieval_goal"):
            await s.retrieve("Dijkstra", ["g99"])
    basic.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("tools,error", [(False, False), (True, False), (True, True)])
async def test_required_backstop_uses_same_executor(tools, error):
    from services.evidence_workflow import run_evidence_workflow

    state = {"project_id": "00000000-0000-0000-0000-000000000001",
             "actor_id": "00000000-0000-0000-0000-000000000002", "user_input": "Dijkstra",
             "enable_retrieval": True, "enable_tools": tools, "constraints": {}}
    loop = AsyncMock(side_effect=RuntimeError("loop failed")) if error else AsyncMock(return_value={"calls": []})
    with patch("services.evidence_workflow.resolve_project_owner", AsyncMock(return_value=state["actor_id"])), \
         patch("services.evidence_workflow.run_tool_calling_loop", loop), \
         patch.object(EvidenceRetrievalSession, "_basic", AsyncMock(return_value={"status": "no_evidence", "sources": []})), \
         patch.object(EvidenceRetrievalSession, "_enhanced", AsyncMock(return_value={"status": "ok", "sources": [source(1)]})), \
         patch("services.workflow_trace.record_tool_call_trace", AsyncMock()):
        _, _, result, records = await run_evidence_workflow(state, {"query_plan": plan()})
    assert result["status"] == "ok"
    assert records[0]["tool"] == "retrieve_evidence"
    assert records[0]["invocation_origin"] == "server_required"


@pytest.mark.asyncio
async def test_invalid_historical_plan_is_not_replaced():
    from services.evidence_workflow import prepare_query_plan

    with patch("agents.llm_client.call_llm_structured", AsyncMock()) as model:
        with pytest.raises(ValueError):
            await prepare_query_plan("Dijkstra", {"query_plan": {}})
    model.assert_not_awaited()


@pytest.mark.asyncio
async def test_upgrade_cannot_widen_scope_or_restart_repair_budget():
    s = session()
    with patch("services.retrieval.retrieve_knowledge_context", AsyncMock(return_value={"status": "no_evidence", "sources": []})) as basic, \
         patch("services.agentic_retrieval.retrieve_agentic_context", AsyncMock(return_value={"status": "ok", "sources": [source(1)]})) as enhanced:
        await s.retrieve("first")
        await s.retrieve("another phrasing")
        await s.repair(s.plan, ["g1"])
    assert basic.await_count == 1
    assert enhanced.await_count == 2  # Explicit tool requests share the upgrade; no extra repair.
    assert basic.call_args.kwargs["selected_materials_only"] is True
    for call in enhanced.call_args_list:
        assert call.kwargs["selected_materials_only"] is True
        assert call.kwargs["owner_id"] == "owner"
        assert call.kwargs["project_id"] == "project"


@pytest.mark.asyncio
async def test_deadline_stops_backend_before_execution():
    s = session()
    s.deadline = 0
    with patch.object(s, "_basic", AsyncMock()) as basic:
        assert (await s.retrieve("Dijkstra"))["status"] == "budget_exceeded"
    basic.assert_not_awaited()


@pytest.mark.asyncio
async def test_basic_fact_generation_gap_spends_the_only_upgrade():
    s = session()
    with patch.object(s, "_basic", AsyncMock(return_value={"status": "ok", "sources": [source(1)]})), \
         patch("services.gap_retrieval.assess_evidence", AsyncMock(return_value={"missing_component_ids": [], "conflicting_component_ids": []})), \
         patch.object(s, "_enhanced", AsyncMock(return_value={"status": "ok", "sources": [source(2)]})) as enhanced:
        assert (await s.retrieve("Dijkstra"))["strategy"] == "basic"
        await s.repair(s.plan, ["g1"])
        stopped = await s.repair(s.plan, ["g1"])
    enhanced.assert_awaited_once()
    assert s.upgraded
    assert stopped["stop_reason"] == "retrieval_limit"
    assert s.result["upgrade_reason"] == "fact_generation_missing_components"


@pytest.mark.asyncio
async def test_authorization_failure_precedes_plan_or_tool_models():
    from services.evidence_workflow import run_evidence_workflow

    with patch("services.evidence_workflow.resolve_project_owner", AsyncMock(side_effect=PermissionError())), \
         patch("services.evidence_workflow.prepare_query_plan", AsyncMock()) as prepare, \
         patch("services.evidence_workflow.run_tool_calling_loop", AsyncMock()) as tools:
        with pytest.raises(PermissionError):
            await run_evidence_workflow({"user_input": "Dijkstra",
                "project_id": "00000000-0000-0000-0000-000000000001"}, {})
    prepare.assert_not_awaited()
    tools.assert_not_awaited()


@pytest.mark.asyncio
async def test_actual_model_loop_uses_new_tool_and_retains_full_evidence(monkeypatch):
    import json
    from dataclasses import replace

    from config import get_settings
    from services.tool_runtime import ToolExecutionContext, run_tool_calling_loop

    s = session(count=2)
    context = replace(ToolExecutionContext.from_project_id("00000000-0000-0000-0000-000000000001"), evidence_session=s)
    responses = [
        {"tool_calls": [{"id": "r1", "name": "retrieve_evidence", "arguments": {"query": "Dijkstra"}}],
         "assistant_message": {"role": "assistant", "tool_calls": []}},
        {"content": "done", "tool_calls": []},
    ]
    monkeypatch.setattr(get_settings(), "tool_result_max_chars", 500)
    big = {**source(1), "content": "evidence " * 150}
    model = AsyncMock(side_effect=responses)
    with patch("agents.llm_client.call_llm", model), \
         patch.object(s, "_enhanced", AsyncMock(return_value={"status": "ok", "sources": [big]})), \
         patch("services.workflow_trace.record_tool_call_trace", AsyncMock()):
        result = await run_tool_calling_loop(system_prompt="tools", user_message="task",
            project_id=str(context.project_id), execution_context=context,
            registry=build_evidence_registry())
    assert result["calls"][0]["invocation_origin"] == "model"
    assert result["calls"][0]["truncated"]
    assert s.result["sources"][0]["content"] == big["content"]
    sent = model.call_args.kwargs["conversation"]
    assert any(item["role"] == "tool" and json.loads(item["content"])["tool"] == "retrieve_evidence" for item in sent)


@pytest.mark.asyncio
async def test_trace_records_origin_and_strategy_without_query_or_content():
    import uuid
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from services.workflow_trace import (
        NodeUsage,
        WorkflowTraceContext,
        _trace_var,
        record_tool_call_trace,
    )

    captured = []
    db = SimpleNamespace(add=captured.append, commit=AsyncMock())
    manager = MagicMock()
    manager.__aenter__ = AsyncMock(return_value=db)
    manager.__aexit__ = AsyncMock(return_value=None)
    context = WorkflowTraceContext(run_id=uuid.uuid4(), enabled=True,
        nodes={"knowledge": NodeUsage(node_id=uuid.uuid4(), node_name="knowledge")},
        active_node_key="knowledge")
    token = _trace_var.set(context)
    try:
        with patch("db.database.async_session_factory", return_value=manager):
            await record_tool_call_trace({"query": "PRIVATE QUERY"}, {
                "tool": "retrieve_evidence", "status": "ok", "invocation_origin": "server_required",
                "data": {"strategy": "agentic", "initial_strategy": "basic", "content": "PRIVATE BODY"}})
    finally:
        _trace_var.reset(token)
    row = captured[0]
    assert row.result_summary["invocation_origin"] == "server_required"
    assert row.result_summary["strategy"] == "agentic"
    assert "PRIVATE" not in str(row.result_summary) + str(row.arguments_summary)


@pytest.mark.asyncio
async def test_provider_unavailable_is_not_repaired_as_invalid_planning(monkeypatch):
    import httpx
    from openai import APIStatusError

    from agents.nodes import planner_node

    response = httpx.Response(402, request=httpx.Request("POST", "https://api.deepseek.com/v1/chat/completions"))
    error = APIStatusError("PRIVATE BODY", response=response, body={"error": "PRIVATE BODY"})
    with patch("agents.nodes.call_llm_structured", AsyncMock(side_effect=error)) as model:
        result = await planner_node({"user_input": "解释BFS", "constraints": {"knowledge_scope": "selected_materials"}})
    model.assert_awaited_once()
    assert result["planning_failure"]["code"] == "provider_balance_unavailable"
    assert result["planning_failure"]["repair_attempts"] == 0
    assert result["teaching_plan"] == {}
    assert result["dsl"] == {}
    assert "PRIVATE" not in str(result)
