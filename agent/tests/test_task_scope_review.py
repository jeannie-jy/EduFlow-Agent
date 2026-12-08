import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from services.task_scope import build_scoped_plan
from services.task_scope_review import apply_scope_review


def test_legacy_plan_review_schema_cannot_invent_component_bindings():
    from services.task_scope_review import scope_review_schema

    assert scope_review_schema(component_plan=False)["properties"]["components"]["maxItems"] == 0
    assert scope_review_schema()["properties"]["components"]["maxItems"] == 56
    topic = "说明相邻比较"
    plan = {"objectives": ["说明相邻比较"], "outline": []}
    response = {"plan_verdict": "supported", "reason": "范围对应", "components": [], "missing_requirements": []}
    assert apply_scope_review(topic, plan, response)["status"] == "advisory_accepted"
    response["plan_verdict"] = "unsupported"
    assert apply_scope_review(topic, plan, response)["status"] == "rejected"
    response["plan_verdict"] = "supported"
    response["missing_requirements"] = [{"teacher_quote": "相邻比较", "question": "哪些元素比较"}]
    assert apply_scope_review(topic, plan, response)["status"] == "rejected"


def example():
    topic = "说明冒泡排序比较哪些元素、什么条件交换"
    raw = {"description": "比较与交换", "kind": "material", "scope": "requested",
           "requirements": [{"question": "比较哪些元素", "task_quote": "比较哪些元素"},
                            {"question": "什么条件交换", "task_quote": "什么条件交换"}],
           "premises": [], "queries": ["bubble sort comparison swap"]}
    query, scope = build_scoped_plan([raw], topic)
    plan = {"query_plan": query, "task_scope": scope, "objectives": ["比较与交换"], "outline": []}
    response = {"plan_verdict": "supported", "reason": "两个原始问题均保留", "components": [
        {"component_id": cid, "verdict": "supported", "reason": "教师明确要求"}
        for cid in ("g1.c1", "g1.c2")]}
    return topic, plan, response


def test_review_is_bound_to_entire_outline_and_remains_advisory():
    topic, plan, response = example()
    first = apply_scope_review(topic, plan, response)
    altered = deepcopy(plan)
    altered["outline"] = [{"title": "额外证明复杂度"}]
    assert first["input_binding"] != apply_scope_review(topic, altered, response)["input_binding"]
    assert first["semantic_alignment_verified"] is False
    assert first["status"] == "advisory_accepted"


def test_missing_requirement_requires_exact_teacher_words():
    topic, plan, response = example()
    response["plan_verdict"] = "unsupported"
    response["missing_requirements"] = [{"teacher_quote": "证明复杂度", "question": "为何为二次复杂度"}]
    with pytest.raises(ValueError, match="unbound_missing_scope_requirement"):
        apply_scope_review(topic, plan, response)


def test_grounded_missing_requirement_still_vetoes_supported_components():
    topic, plan, response = example()
    response["missing_requirements"] = [{"teacher_quote": "什么条件交换", "question": "什么条件交换"}]
    assert apply_scope_review(topic, plan, response)["status"] == "rejected"


def test_no_missing_requirement_does_not_override_component_rejection():
    topic, plan, response = example()
    response["missing_requirements"] = []
    response["components"][0]["verdict"] = "unsupported"
    assert apply_scope_review(topic, plan, response)["status"] == "rejected"


def test_new_model_contract_requires_grounded_missing_diagnostics():
    from services.task_scope_review import scope_review_schema
    assert "missing_requirements" in scope_review_schema()["required"]


@pytest.mark.parametrize("scope_kind", ["delivery_control", "retrieval_preparation"])
def test_supported_verdict_cannot_promote_delivery_rules_into_teaching_facts(scope_kind):
    from services.scope_planning import protected_requirements

    topic, plan, response = example()
    response["components"][0]["scope_kind"] = scope_kind
    response["components"][1]["scope_kind"] = "teaching_content"
    receipt = apply_scope_review(topic, plan, response)
    assert receipt["status"] == "rejected"
    assert receipt["scope_issues"] == [{"component_id": "g1.c1", "code": "non_teaching_component", "scope_kind": scope_kind}]
    assert [r["prior_planner_question"] for r in protected_requirements(plan, receipt)] == ["什么条件交换"]
    assert response["components"][0]["verdict"] == "supported"  # Preserve model diagnostics.


def test_new_kind_contract_is_bounded_but_historical_receipts_stay_readable():
    from services.task_scope_review import scope_review_schema

    item = scope_review_schema()["properties"]["components"]["items"]
    assert "scope_kind" in item["required"]
    topic, plan, response = example()
    assert apply_scope_review(topic, plan, response)["status"] == "advisory_accepted"
    response["components"][0]["scope_kind"] = "applicability"
    assert apply_scope_review(topic, plan, response)["status"] == "advisory_accepted"
    response["components"][0]["scope_kind"] = "anything"
    with pytest.raises(ValueError, match="invalid_task_scope_review_kind"):
        apply_scope_review(topic, plan, response)


def test_saved_dijkstra_failure_cannot_claim_invented_teacher_words():
    path = Path(__file__).resolve().parents[1] / "evals/datasets/teaching_local_retest_20261029/selected-diagnostic.json"
    case = next(c for c in json.loads(path.read_text(encoding="utf-8"))["cases"]
                if c["case_id"] == "retest_dijkstra_updates")
    topic, plan = case["question"], case["teaching_plan"]
    original = deepcopy(plan["scope_review"]["response"])
    assert apply_scope_review(topic, plan, original)["status"] == "rejected"
    original["missing_requirements"] = [{"teacher_quote": "更新距离数组", "question": "距离数组如何更新"}]
    with pytest.raises(ValueError, match="unbound_missing_scope_requirement"):
        apply_scope_review(topic, plan, original)


@pytest.mark.parametrize("verdict", ["unsupported", "uncertain"])
def test_veto_cannot_silently_drop_a_requirement(verdict):
    topic, plan, response = example()
    original = deepcopy(plan)
    response["components"][1]["verdict"] = verdict
    assert apply_scope_review(topic, plan, response)["status"] == "rejected"
    assert original == plan


@pytest.mark.parametrize("change", ["missing", "duplicate", "foreign"])
def test_all_components_must_be_reviewed_once(change):
    topic, plan, response = example()
    if change == "missing":
        response["components"].pop()
    else:
        response["components"][1]["component_id"] = "g1.c1" if change == "duplicate" else "g8.c1"
    with pytest.raises(ValueError):
        apply_scope_review(topic, plan, response)


@pytest.mark.asyncio
async def test_baseline_scope_failure_stops_before_knowledge_or_coder():
    from agents.nodes import planner_node

    output = {"objectives": ["比较元素", "证明复杂度"], "outline": [],
              "estimated_total_frames": 3, "teaching_approach": "解释",
              "suggested_parameters": [{"key": "size"}]}
    output["query_goals"] = [{"description": "元素比较", "kind": "material", "scope": "requested",
        "requirements": [{"question": "比较哪些元素", "task_quote": "说明比较哪些元素"}],
        "premises": [], "queries": ["比较元素"]}]
    review = {"plan_verdict": "unsupported", "reason": "额外复杂度证明",
        "components": [{"component_id": "g1.c1", "verdict": "supported", "reason": "教师要求",
                        "scope_kind": "teaching_content"}], "missing_requirements": []}
    for row in review["components"]:
        row.update(task_relation="explicit", teacher_quote="说明比较哪些元素", necessity="")
    with patch("agents.nodes.call_llm_structured", new=AsyncMock(side_effect=[output, review, output, review])) as model:
        result = await planner_node({"user_input": "说明比较哪些元素", "constraints": {"knowledge_scope": "selected_materials"}})
    assert model.await_count == 4
    assert model.call_args_list[1].kwargs["output_schema"]["properties"]["components"]["maxItems"] == 56
    assert "说明比较哪些元素" in model.call_args_list[1].kwargs["user_message"]
    assert result["planning_failure"]["code"] == "task_scope_review_rejected"
    assert result["status"] == "failed" and result["dsl"] == {}
    assert result["teaching_plan"]["scope_replanning"]["repair_attempts"] == 1


def relation_response():
    topic, plan, response = example()
    for row in response["components"]:
        row.update(scope_kind="teaching_content", task_relation="explicit", teacher_quote=topic, necessity="")
    return topic, plan, response


@pytest.mark.parametrize("relation", ["extra", "uncertain"])
def test_extra_consistency_obligation_cannot_pass_even_with_supported_verdict(relation):
    topic, plan, response = relation_response()
    response["components"][0]["task_relation"] = relation
    result = apply_scope_review(topic, plan, response, require_relations=True)
    assert result["status"] == "rejected"
    assert result["schema_version"] == "task-scope-review-v3"
    from services.scope_planning import protected_requirements
    assert len(protected_requirements(plan, result)) == 1


@pytest.mark.parametrize("change", ["missing", "unbound", "necessity"])
def test_new_scope_contract_requires_grounded_relationships(change):
    topic, plan, response = relation_response()
    row = response["components"][0]
    if change == "missing":
        del row["task_relation"]
    elif change == "unbound":
        row["teacher_quote"] = "未要求的一致性证明"
    else:
        row["task_relation"] = "necessary_decomposition"
    with pytest.raises(ValueError):
        apply_scope_review(topic, plan, response, require_relations=True)


def test_explicit_questions_and_necessary_applicability_remain_advisory_only():
    topic, plan, response = relation_response()
    response["components"][1].update(scope_kind="applicability", task_relation="necessary_decomposition",
                                      necessity="此条件决定所问交换操作是否发生")
    receipt = apply_scope_review(topic, plan, response, require_relations=True)
    assert receipt["status"] == "advisory_accepted"
    assert receipt["semantic_alignment_verified"] is False


def test_coordinated_questions_share_exact_teacher_quote_without_erasing_veto():
    _, plan, response = relation_response()
    topic = "仅依据 dijkstra.py，说明 reverse_path 的初始化、循环条件、顶点插入和父节点移动。"
    for row in response["components"]:
        row["teacher_quote"] = "说明 reverse_path 的循环条件"
    with pytest.raises(ValueError, match="invalid_task_relation"):
        apply_scope_review(topic, plan, response, require_relations=True)
    for row in response["components"]:
        row.pop("teacher_quote")
        row["teacher_quote_id"] = "T1"
    response["components"][0]["scope_kind"] = "retrieval_preparation"
    receipt = apply_scope_review(topic, plan, response, require_relations=True)
    assert receipt["status"] == "rejected"
    assert all(row["teacher_quote"] == topic for row in receipt["response"]["components"])
    assert "teacher_quote_id" in response["components"][0]
    response["components"][0]["teacher_quote_id"] = "T99"
    with pytest.raises(ValueError, match="invalid_teacher_review_quote_id"):
        apply_scope_review(topic, plan, response, require_relations=True)
