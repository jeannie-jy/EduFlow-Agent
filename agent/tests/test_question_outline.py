import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from services.query_plan import build_query_plan
from services.question_outline import project_question_outline
from services.scope_planning import resolve_scope
from services.task_scope import build_scoped_plan


def saved_dijkstra():
    path = Path(__file__).parents[1] / "evals/datasets/teaching_enablement_retest_20261028_deliveryfix/selected-diagnostic.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    case = next(c for c in saved["cases"] if c["case_id"] == "retest_dijkstra_updates")
    return case["scope_replanning"]["attempts"][1]["candidate"]


def test_saved_dijkstra_questions_replace_independent_theory_outline_without_dropping_components():
    raw = saved_dijkstra()
    result = project_question_outline(raw)
    assert result["query_plan"] == raw["query_plan"]
    assert result["task_scope"] == raw["task_scope"]
    assert "归纳边权为正" in json.dumps(raw["outline"], ensure_ascii=False)
    assert "归纳边权为正" not in json.dumps(result["outline"], ensure_ascii=False)
    expected = [c["description"] for g in raw["query_plan"]["goals"] for c in g["components"]]
    assert [q for step in result["outline"] for q in step["key_points"]] == expected
    assert result["question_outline"]["query_plan_digest"] == raw["query_plan"]["plan_digest"]
    assert not result["question_outline"]["semantic_alignment_verified"]


def test_short_task_has_no_required_intro_or_repeated_summary_frames():
    plan = {"query_plan": build_query_plan([{"description": question, "kind": "material",
        "requirements": [question], "premises": [], "queries": [question]}
        for question in ("比较哪些元素", "何时交换")], "教师问题"),
        "outline": [{"title": "额外背景和理论", "estimated_frames": 8}]}
    result = project_question_outline(plan)
    assert result["estimated_total_frames"] == 2
    assert len(result["outline"]) == 2 and all(step["estimated_frames"] == 1 for step in result["outline"])


def test_given_input_retains_only_teacher_literal_not_a_model_applicability_question():
    topic = "限定边权为正，说明前驱更新"
    raw = {"description": "前驱更新", "kind": "material", "scope": "requested",
        "requirements": [{"question": "前驱如何更新", "task_quote": "前驱更新"}],
        "premises": [{"question": "该逻辑是否依赖正边权", "required_for": 1,
            "necessity": "教师给定输入", "basis": "teacher_given", "task_quote": "限定边权为正"}],
        "queries": ["Dijkstra predecessor"]}
    query, scope = build_scoped_plan([raw], topic)
    assert scope["input_assumptions"][0]["task_quote"] == "限定边权为正"
    assert "planner_interpretation" not in scope["input_assumptions"][0]
    assert len(query["goals"][0]["components"]) == 1


def test_explicit_simulation_keeps_multistep_space_and_all_applicability_questions():
    query = build_query_plan([{"description": "执行给定输入", "kind": "simulation",
        "requirements": ["状态如何变化"], "premises": ["输入满足什么条件"], "queries": ["simulation"]}], "推演一次")
    result = project_question_outline({"query_plan": query})
    assert result["outline"][0]["estimated_frames"] >= 3
    assert result["outline"][0]["key_points"] == ["状态如何变化", "输入满足什么条件"]


def test_material_walkthrough_allocates_separate_procedure_and_example_frames():
    query = build_query_plan([
        {"description": "贪心策略", "kind": "material", "requirements": ["局部最优是什么", "执行流程是什么"],
         "premises": [], "queries": ["greedy procedure"]},
        {"description": "贪心应用", "kind": "material", "requirements": ["给出典型示例"],
         "premises": [], "queries": ["greedy example"]},
    ], "贪心策略")
    plan = project_question_outline({"query_plan": query})
    assert [step["estimated_frames"] for step in plan["outline"]] == [2, 2]
    assert plan["estimated_total_frames"] == 4
    assert plan["query_plan"] == query


@pytest.mark.asyncio
async def test_repair_can_correct_inferred_kind_but_still_needs_fresh_semantic_review():
    topic = "说明前驱更新"
    raw = {"description": "前驱更新", "kind": "simulation", "scope": "requested",
        "requirements": [{"question": "前驱如何更新", "task_quote": topic}], "premises": [], "queries": [topic]}
    corrected = {"query_goals": [{**raw, "kind": "material"}]}
    first = {"plan_verdict": "unsupported", "reason": "解释不等于执行", "components": [
        {"component_id": "g1.c1", "verdict": "supported", "reason": "问题本身保留"}]}
    final = {"plan_verdict": "supported", "reason": "按原问题解释", "components": first["components"]}

    def normalize(candidate):
        candidate = deepcopy(candidate)
        candidate["query_plan"], candidate["task_scope"] = build_scoped_plan(candidate.pop("query_goals"), topic)
        return project_question_outline(candidate)

    review = AsyncMock(side_effect=[first, final])
    result, failure = await resolve_scope(topic, {"query_goals": [raw]}, normalize=normalize,
        review=review, replan=AsyncMock(return_value=corrected))
    assert failure is None and review.await_count == 2
    assert result["query_plan"]["goals"][0]["kind"] == "material"
