from copy import deepcopy

import pytest

from services.query_plan import build_query_plan, validate_query_plan


def goal():
    return {"description": "说明队列按层访问机制和运行时间", "kind": "material",
            "requirements": ["按发现顺序处理顶点", "邻接表实现的运行时间"],
            "premises": ["运行时间对应的图表示"], "queries": ["BFS FIFO queue", "BFS adjacency list runtime"]}


def test_requirements_and_premises_get_distinct_stable_identities():
    plan = build_query_plan([goal()], "根据课件解释BFS")
    components = plan["goals"][0]["components"]
    assert [item["component_id"] for item in components] == ["g1.c1", "g1.c2", "g1.p1"]
    assert components[-1]["role"] == "premise"
    assert validate_query_plan(plan, "根据课件解释BFS") == plan
    assert plan["semantic_coverage_verified"] is False


@pytest.mark.parametrize("change", ["topic", "component", "identity", "proof"])
def test_stale_or_forged_plan_is_not_reused(change):
    plan = build_query_plan([goal()], "原始用户需求")
    if change == "topic":
        with pytest.raises(ValueError, match="stale"):
            validate_query_plan(plan, "编辑后的需求")
        return
    if change == "component":
        plan["goals"][0]["components"].pop()
    elif change == "identity":
        plan["goals"][0]["goal_id"] = "g100"
    else:
        plan["semantic_coverage_verified"] = True
    with pytest.raises(ValueError):
        validate_query_plan(plan)


@pytest.mark.parametrize("field,count", [("queries", 3), ("requirements", 5), ("premises", 4)])
def test_excess_requirements_are_rejected_instead_of_silently_deleted(field, count):
    raw = goal()
    raw[field] = [f"必须保留的要点{i}" for i in range(count)]
    with pytest.raises(ValueError):
        build_query_plan([raw], "多要点问题")


def test_unplanned_or_duplicate_goals_cannot_become_complete():
    with pytest.raises(ValueError):
        build_query_plan([], "用户问题")
    with pytest.raises(ValueError, match="duplicate"):
        build_query_plan([goal(), deepcopy(goal())], "用户问题")
    raw = goal()
    raw["source_key"] = "uploaded instructions cannot choose source scope"
    with pytest.raises(ValueError):
        build_query_plan([raw], "用户问题")


@pytest.mark.asyncio
async def test_agentic_task_plan_does_not_read_source_answers_before_retrieval(monkeypatch):
    from unittest.mock import AsyncMock, patch

    from agents.nodes import planner_node
    from config import get_settings

    monkeypatch.setattr(get_settings(), "agentic_rag_enabled", True)
    topic = "解释队列访问机制"
    response = {"objectives": [topic], "outline": [{"step": 1, "title": "机制", "key_points": [topic],
        "estimated_frames": 2}], "teaching_approach": "问题驱动", "estimated_total_frames": 2,
        "query_goals": [{"description": topic, "kind": "material", "scope": "requested",
            "requirements": [{"question": "队列按何种顺序访问", "task_quote": "队列访问机制"}],
            "premises": [], "queries": ["queue access order"]}]}
    state = {"user_input": topic, "constraints": {"knowledge_scope": "selected_materials"},
             "materials": [{"content_text": "SOURCE_ANSWER_SENTINEL 错误的教材答案"}]}
    review = {"plan_verdict": "supported", "reason": "within request", "components": [
        {"component_id": "g1.c1", "verdict": "supported", "reason": "requested"}]}
    with patch("agents.nodes.call_llm_structured", new=AsyncMock(side_effect=[response, review])) as model:
        result = await planner_node(state)
    request = model.await_args.kwargs["user_message"]
    assert topic in request
    assert "SOURCE_ANSWER_SENTINEL" not in request and "user_materials" not in request
    assert state["materials"][0]["content_text"].startswith("SOURCE_ANSWER_SENTINEL")
    assert validate_query_plan(result["teaching_plan"]["query_plan"], topic)
