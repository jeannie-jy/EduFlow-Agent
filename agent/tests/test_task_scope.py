from copy import deepcopy

import pytest

from services.task_scope import build_scoped_plan
from services.teaching_evidence import build_pack


def scoped_goal(question="栈何时移除顶部元素", *, scope="requested"):
    return {"description": question, "kind": "material", "scope": scope,
            "requirements": [{"question": question, "task_quote": "何时移除顶部元素"}],
            "premises": [], "queries": ["stack pop removal condition"]}


def test_small_task_has_one_obligation_and_optional_explanation_is_not_a_gap():
    topic = "解释栈何时移除顶部元素"
    optional = scoped_goal("补充栈的内存布局和其他容器比较", scope="optional_extension")
    plan, scope = build_scoped_plan([scoped_goal(), optional], topic)
    pack = build_pack([], [], {"query_plan": plan})
    assert pack["missing_component_ids"] == ["g1.c1"]
    assert len(scope["optional_extensions"]) == 1
    assert scope["semantic_alignment_verified"] is False
    assert scope["prerequisite_dependencies"] == []
    anchor = scope["requirement_anchors"][0]
    assert topic[anchor["start"]:anchor["end"]] == anchor["task_quote"]


def test_necessary_preconditions_remain_mandatory_and_link_to_their_conclusion():
    topic = "说明哈希表查询的时间复杂度"
    raw = scoped_goal("查询的时间复杂度是什么")
    raw["requirements"][0]["task_quote"] = "查询的时间复杂度"
    raw["premises"] = [{"question": "该复杂度对散列分布和负载有什么限制", "required_for": 1,
                        "necessity": "不同分布与负载可能改变查询复杂度，不能省略该结论的条件"}]
    plan, scope = build_scoped_plan([raw], topic)
    pack = build_pack([], [], {"query_plan": plan})
    assert pack["missing_component_ids"] == ["g1.c1", "g1.p1"]
    assert scope["prerequisite_dependencies"][0]["required_for_component_id"] == "g1.c1"


def test_given_input_is_preserved_without_becoming_a_source_gap():
    topic = "限定本题输入所有边权为正，解释如何更新前驱"
    raw = scoped_goal("前驱何时怎样更新")
    raw["requirements"][0]["task_quote"] = "更新前驱"
    raw["premises"] = [
        {"question": "本题的边权输入限制", "required_for": 1, "necessity": "保持教师给定的输入范围",
         "basis": "teacher_given", "task_quote": "限定本题输入所有边权为正"},
        {"question": "资料中该操作依赖哪些接口条件", "required_for": 1, "necessity": "需要检查实现条件",
         "basis": "source_applicability", "task_quote": ""},
    ]
    plan, scope = build_scoped_plan([raw], topic)
    assert build_pack([], [], {"query_plan": plan})["missing_component_ids"] == ["g1.c1", "g1.p1"]
    assert scope["input_assumptions"][0]["task_quote"] == "限定本题输入所有边权为正"
    assert scope["input_assumptions"][0]["source_verification_required"] is False
    assert scope["prerequisite_dependencies"][0]["component_id"] == "g1.p1"
    assert plan["goals"][0]["components"][1]["description"] == "资料中该操作依赖哪些接口条件"
    raw["premises"][0]["task_quote"] = "用户没有给定的假设"
    with pytest.raises(ValueError, match="task_anchor_not_in_user_request"):
        build_scoped_plan([raw], topic)


@pytest.mark.parametrize("change,error", [
    ("fabricated_quote", "task_anchor_not_in_user_request"),
    ("unlinked_condition", "unknown_prerequisite_requirement"),
    ("legacy", "explicit_task_scope_required"),
    ("only_optional", "invalid_query_plan"),
])
def test_unanchored_or_unplanned_requirements_fail_instead_of_disappearing(change, error):
    raw = deepcopy(scoped_goal())
    if change == "fabricated_quote":
        raw["requirements"][0]["task_quote"] = "比较内存布局"
    elif change == "unlinked_condition":
        raw["premises"] = [{"question": "内存布局", "required_for": 2, "necessity": "额外补充"}]
    elif change == "legacy":
        raw.pop("scope")
    else:
        raw["scope"] = "optional_extension"
    with pytest.raises(ValueError, match=error):
        build_scoped_plan([raw], "解释栈何时移除顶部元素")
def test_short_request_schema_uses_literal_clauses_not_model_paraphrases():
    from services.task_scope import scoped_goals_schema, teacher_quote_options

    topic = "限定本题输入图中所有边权为正。根据代码解释Dijkstra如何比较新旧距离，更新了前驱和队列优先级。"
    schema = scoped_goals_schema(topic)["items"]["properties"]
    choices = schema["requirements"]["items"]["properties"]["task_quote"]["enum"]
    assert choices and all(quote in topic for quote in choices)
    assert "更新了前驱和队列优先级" in choices
    assert "更新前驱" not in choices
    assert "限定本题输入所有边权为正" not in choices
    assert teacher_quote_options("很长" * 241) == []


