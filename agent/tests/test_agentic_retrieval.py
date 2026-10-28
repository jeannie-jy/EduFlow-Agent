import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from services.agentic_retrieval import fuse_goal_candidates, retrieve_agentic_context
from services.query_plan import build_query_plan
from services.retrieval_diagnostics import SearchResults


def row(index, content=None):
    return {"chunk_id": str(uuid.UUID(int=index + 1)), "source_key": "authorized-source", "version": "v3",
            "content": content or f"完整的必答证据说明{index}。", "title": "course", "locator": "section:1;char:0-20",
            "content_kind": "paragraph", "matched_by": ["keyword"], "rrf_score": 0.01}


def goal(description, queries):
    return {"description": description, "kind": "material", "requirements": [description],
            "premises": [], "queries": queries}


def test_two_query_union_is_capped_after_fusion_with_exclusions_preserved():
    first = [row(index) for index in range(40)]
    second = [row(index) for index in range(30, 70)]
    selected, excluded = fuse_goal_candidates([("q1", first), ("q2", second)])
    assert len(selected) == 40 and len(excluded) == 30
    assert all(len(item["matched_queries"]) == 2 for item in selected[:10])
    assert {item["chunk_id"] for item in selected} | {item["chunk_id"] for item in excluded} == {item["chunk_id"] for item in first + second}
    with pytest.raises(ValueError, match="changed"):
        fuse_goal_candidates([("q1", first), ("q2", [{**first[0], "content": "tampered"}])])


@pytest.mark.asyncio
async def test_atomic_goal_ranking_and_parent_expansion_remain_separate_and_bounded():
    topic = "讲解机制和复杂度"
    plan = build_query_plan([goal("机制", ["mechanism", "shared"]), goal("复杂度", ["runtime", "shared"])], topic)
    session = object()
    @asynccontextmanager
    async def factory():
        yield session
    first, second, neighbor = row(0, "机制原文。" * 50), row(1, "复杂度原文。" * 50), row(2, "父级前提。" * 50)
    async def search(_session, query, **kwargs):
        assert kwargs["scope_filter"] == "teacher" and kwargs["candidate_profile"] == "agentic_v3"
        assert kwargs["top_k"] == 40
        return SearchResults([second if query == "runtime" else first], channels=["keyword"],
                             degradation_reason="embedding_not_configured", candidate_counts={"keyword": 1})
    async def rank(query, pool):
        return sorted(pool, key=lambda item: item["chunk_id"] == second["chunk_id"] if query == "复杂度" else item["chunk_id"] == first["chunk_id"], reverse=True), {"device": "cpu"}
    async def expand(_session, rows, **kwargs):
        return [*rows, {**neighbor, "context_supplement": True}]
    with (
        patch("db.database.async_session_factory", factory),
        patch("services.knowledge_library.search_library", new=AsyncMock(side_effect=search)) as searches,
        patch("services.local_reranker.rerank_candidates", new=AsyncMock(side_effect=rank)),
        patch("services.retrieval._supplement_material_context", new=AsyncMock(side_effect=expand)),
        patch("services.agentic_retrieval.get_settings", return_value=SimpleNamespace(retrieval_context_max_chars=650)),
    ):
        result = await retrieve_agentic_context(topic, plan, project_id=str(uuid.uuid4()), owner_id=str(uuid.uuid4()))
    assert searches.await_count == 3  # Reuse the shared query instead of charging twice.
    assert result["status"] == "ok" and result["context_chars"] <= 650
    assert {item["chunk_id"] for item in result["sources"]} == {first["chunk_id"], second["chunk_id"]}
    traces = result["trace"]["goal_traces"]
    assert result["trace"]["case_ranking_protocol"] == "case_round_robin_top5_before_expansion_v1"
    assert [item["chunk_id"] for item in result["trace"]["case_ranked_chunks"]][:2] == [first["chunk_id"], second["chunk_id"]]
    assert neighbor["chunk_id"] not in {item["chunk_id"] for item in result["trace"]["case_ranked_chunks"]}
    assert traces[0]["top5_chunk_ids"][0] == first["chunk_id"]
    assert traces[1]["top5_chunk_ids"][0] == second["chunk_id"]
    assert all(neighbor["chunk_id"] not in item["top5_chunk_ids"] for item in traces)
    assert result["semantic_coverage_verified"] is False
    assert all(item["evidence_status"] == "semantic_grading_pending" for item in traces)


@pytest.mark.asyncio
async def test_retrieval_outage_is_not_classified_as_missing_course_content():
    plan = build_query_plan([goal("机制", ["topic"])], "用户问题")
    with patch("db.database.async_session_factory", side_effect=ConnectionError("offline database")):
        result = await retrieve_agentic_context("用户问题", plan, project_id=str(uuid.uuid4()), owner_id=str(uuid.uuid4()))
    assert result["status"] == "unavailable" and result["error_type"] == "ConnectionError"
    assert not result["sources"]


@pytest.mark.asyncio
async def test_planner_adds_atomic_goals_and_independent_scope_veto(monkeypatch):
    from agents.nodes import planner_node
    from config import get_settings

    monkeypatch.setattr(get_settings(), "agentic_rag_enabled", True)
    raw_goal = goal("解释机制", ["mechanism", "mechanism equivalent"])
    raw_goal["scope"] = "requested"
    raw_goal["requirements"] = [{"question": "解释机制", "task_quote": "解释机制"}]
    output = {"objectives": ["解释机制"], "outline": [], "estimated_total_frames": 3,
              "teaching_approach": "依据资料", "suggested_parameters": [{"key": "size"}],
              "query_goals": [raw_goal]}
    review = {"plan_verdict": "supported", "reason": "within request", "components": [
        {"component_id": "g1.c1", "verdict": "supported", "reason": "requested"}]}
    with patch("agents.nodes.call_llm_structured", new=AsyncMock(side_effect=[output, review])) as llm:
        result = await planner_node({"user_input": "解释机制", "constraints": {"knowledge_scope": "selected_materials"}})
    assert llm.await_count == 2
    assert "query_goals" in llm.await_args_list[0].kwargs["output_schema"]["required"]
    assert result["teaching_plan"]["query_plan"]["goals"][0]["components"][0]["description"] == "解释机制"
    assert "query_goals" not in result["teaching_plan"]
