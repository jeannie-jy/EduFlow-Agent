from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from services.query_plan import validate_query_plan
from services.question_outline import project_question_outline
from services.scope_planning import resolve_scope
from services.scope_projection import project_reviewed_delivery_controls
from services.task_scope import build_scoped_plan
from services.task_scope_review import apply_scope_review, scope_review_input
from services.teaching_evidence import digest


def fixture(*, dependency=False, reverse=False):
    topic = "说明参数类型，并用原文引用；证据不足时保留缺口"
    content = {"description": "参数类型", "kind": "material", "scope": "requested",
        "requirements": [{"question": "参数类型是什么", "task_quote": "说明参数类型"}],
        "premises": [], "queries": ["parameter type"]}
    control = {"description": "引用规范", "kind": "material", "scope": "requested",
        "requirements": [{"question": "如何标注引用", "task_quote": "并用原文引用"}],
        "premises": [], "queries": ["citation policy"]}
    if dependency:
        control["premises"] = [{"question": "该条件是否必须核查", "required_for": 1,
            "necessity": "该条件限制所请求结论", "basis": "source_applicability", "task_quote": ""}]
    raw = [control, content] if reverse else [content, control]

    def normalize(candidate):
        result = deepcopy(candidate)
        result["query_plan"], result["task_scope"] = build_scoped_plan(result.pop("query_goals"), topic)
        return project_question_outline(result)

    def response(plan):
        return {"plan_verdict": "supported", "reason": "内容支持，引用要求属于交付控制", "missing_requirements": [],
            "components": [{"component_id": c["component_id"], "verdict": "supported", "reason": "范围复核建议",
                "scope_kind": "delivery_control" if c["description"] == "如何标注引用" else
                              "applicability" if c["role"] == "premise" else "teaching_content"}
                for g in plan["query_plan"]["goals"] for c in g["components"]]}

    initial = {"query_goals": raw}
    plan = normalize(initial)
    return topic, initial, plan, normalize, response


@pytest.mark.parametrize("reverse", [False, True])
def test_controls_move_to_delivery_metadata_with_bound_component_remapping(reverse):
    topic, _, plan, _, response = fixture(reverse=reverse)
    original = deepcopy(plan)
    receipt = apply_scope_review(topic, plan, response(plan))
    projected = project_reviewed_delivery_controls(topic, plan, receipt)
    assert plan == original
    assert projected["query_plan"] == validate_query_plan(projected["query_plan"], topic)
    assert len(projected["query_plan"]["goals"]) == 1
    assert projected["query_plan"]["goals"][0]["components"][0]["description"] == "参数类型是什么"
    assert projected["delivery_controls"][0]["teacher_quote"] == "并用原文引用"
    assert projected["delivery_controls"][0]["instruction"] == "如何标注引用"
    review = projected["scope_review"]
    assert review["review_origin"] == "projected_existing_review"
    assert review["input_binding"] == digest(scope_review_input(topic, projected))
    assert review["projection"]["source_input_binding"] == receipt["input_binding"]
    if reverse:
        assert review["projection"]["component_id_mapping"] == {"g2.c1": "g1.c1"}
    from agents.nodes import _compact_coder_context
    compact = _compact_coder_context(user_input=topic, teaching_plan=projected, knowledge_graph={},
                                    constraints={}, required_concepts=[])
    assert compact["delivery_controls"] == projected["delivery_controls"]


@pytest.mark.parametrize("change", ["stale", "content_veto", "missing", "preparation", "all_controls"])
def test_projection_cannot_override_missing_questions_or_other_scope_vetoes(change):
    topic, _, plan, _, response = fixture()
    data = response(plan)
    if change == "content_veto":
        data["components"][0]["verdict"] = "unsupported"
    elif change == "missing":
        data["missing_requirements"] = [{"teacher_quote": "说明参数类型", "question": "还需回答的问题"}]
    elif change == "preparation":
        data["components"][1]["scope_kind"] = "retrieval_preparation"
    elif change == "all_controls":
        data["components"][0]["scope_kind"] = "delivery_control"
    receipt = apply_scope_review(topic, plan, data)
    if change == "stale":
        plan["outline"][0]["title"] = "changed after review"
    assert project_reviewed_delivery_controls(topic, plan, receipt) is None


def test_projection_never_orphans_an_applicability_premise():
    topic, _, plan, _, response = fixture(dependency=True)
    receipt = apply_scope_review(topic, plan, response(plan))
    assert project_reviewed_delivery_controls(topic, plan, receipt) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_final_typed_projection_preserves_two_review_one_replan_bound(enabled):
    topic, initial, _, normalize, response = fixture()
    review = AsyncMock(side_effect=response)
    repair = AsyncMock(return_value=deepcopy(initial))
    plan, failure = await resolve_scope(topic, initial, normalize=normalize, review=review, replan=repair,
                                       project_controls=enabled)
    assert review.await_count == 2 and repair.await_count == 1
    assert plan["scope_replanning"]["repair_attempts"] == 1
    if enabled:
        assert failure is None
        assert plan["scope_replanning"]["stop_reason"] == "scope_accepted_after_control_projection"
        assert plan["scope_review"]["semantic_alignment_verified"] is False
        assert plan["scope_replanning"]["attempts"][1]["review"]["status"] == "rejected"
        assert plan["scope_replanning"]["attempts"][1]["control_projection"]
    else:
        assert failure["code"] == "task_scope_review_rejected"
