from copy import deepcopy

import pytest

from services.task_scope import UnrequestedOutputOrder, build_scoped_plan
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


def test_parallel_operations_and_explicit_output_order_have_distinct_scope():
    quote = "首次发现、等深发现、更深发现及反向恢复各做什么"
    topic = f"只依据《祖先便签》的资料制作教学课件。只保留最短路线的所有前驱时，{quote}？"
    goal = scoped_goal()
    actions = ["首次发现", "等深发现", "更深发现", "反向恢复"]
    goals = [dict(goal, description=action, requirements=[
        {"question": f"{action}做什么？", "task_quote": quote}]) for action in actions]
    extra = {"question": "资料中，反向恢复如何得到最终输出顺序？", "task_quote": quote}
    goals[-1]["requirements"].append(extra)
    with pytest.raises(ValueError, match="unrequested_output_order"):
        build_scoped_plan(goals, topic)
    explicit, _ = build_scoped_plan(goals, topic + "另请说明最终输出顺序。")
    assert explicit["goals"][-1]["components"][-1]["description"] == extra["question"]
    goals[-1]["requirements"].pop()
    repaired, _ = build_scoped_plan(goals, topic)
    assert [g["components"][0]["description"] for g in repaired["goals"]] == [f"{a}做什么？" for a in actions]


@pytest.mark.parametrize("field", ["g1.c1", "g1.description", "g1.queries[0]"])
def test_output_order_feedback_identifies_only_the_added_clause(field):
    quote = "首次发现、等深发现、更深发现及反向恢复各做什么"
    question = "反向恢复最短路线时，资料记载从哪一项开始、依据什么移到前一项、何时终止"
    flagged = question + "、怎样恢复输出顺序？"
    goal = scoped_goal(question)
    goal["requirements"] = [{"question": flagged if field == "g1.c1" else question, "task_quote": quote}]
    if field == "g1.description":
        goal["description"] = flagged
    if field == "g1.queries[0]":
        goal["queries"] = [flagged]
    with pytest.raises(UnrequestedOutputOrder) as caught:
        build_scoped_plan([goal], quote + "？")
    assert caught.value.details == {"field": field, "text": flagged, "task_quote": quote,
                                    "flagged_clauses": ["怎样恢复输出顺序"]}
    build_scoped_plan([goal], quote + "？还须解释最终输出顺序。")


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


def test_short_quote_selectors_resolve_exact_original_text_and_given_inputs():
    from services.task_scope import scoped_goals_schema, teacher_quote_choices

    topic = "限定本题参数为正，说明容器何时移除顶部元素。"
    choices = teacher_quote_choices(topic)
    required = next(key for key, text in choices.items() if text == "说明容器何时移除顶部元素")
    given = next(key for key, text in choices.items() if text == "限定本题参数为正")
    schema = scoped_goals_schema(topic, use_quote_ids=True)["items"]["properties"]
    assert "task_quote" not in schema["requirements"]["items"]["properties"]
    assert schema["requirements"]["items"]["properties"]["task_quote_id"]["enum"] == list(choices)
    raw = scoped_goal()
    raw["requirements"] = [{"question": "移除条件是什么", "task_quote_id": required}]
    raw["premises"] = [{"question": "本题参数的限制", "required_for": 1, "necessity": "保持指定输入范围",
                         "basis": "teacher_given", "task_quote_id": given}]
    plan, scope = build_scoped_plan([raw], topic)
    anchor = scope["requirement_anchors"][0]
    assert anchor["task_quote"] == topic[anchor["start"]:anchor["end"]] == choices[required]
    assert scope["input_assumptions"][0]["task_quote"] == choices[given]
    assert len(plan["goals"][0]["components"]) == 1
    assert scope["semantic_alignment_verified"] is False


@pytest.mark.parametrize("choice", ["T999", "t1", "1", None, 1, []])
def test_quote_selector_is_closed_and_never_repairs_or_guesses_unknown_ids(choice):
    raw = scoped_goal()
    raw["requirements"] = [{"question": "移除条件是什么", "task_quote_id": choice}]
    with pytest.raises(ValueError, match="unknown_teacher_quote_id"):
        build_scoped_plan([raw], "解释容器何时移除顶部元素")


def test_quote_selectors_do_not_erase_source_conditions_or_legacy_anchor_failures():
    topic = "解释容器何时移除顶部元素"
    raw = scoped_goal()
    raw["requirements"] = [{"question": "移除条件是什么", "task_quote_id": "T1"}]
    raw["premises"] = [{"question": "接口使用前提是什么", "required_for": 1, "necessity": "核对接口条件",
                         "basis": "source_applicability", "task_quote_id": ""}]
    plan, scope = build_scoped_plan([raw], topic)
    assert len(plan["goals"][0]["components"]) == 2
    assert scope["prerequisite_dependencies"][0]["component_id"] == "g1.p1"
    raw["premises"][0]["task_quote_id"] = "T1"
    with pytest.raises(ValueError, match="source_condition_task_quote_must_be_empty"):
        build_scoped_plan([raw], topic)
    legacy = scoped_goal()
    legacy["requirements"][0]["task_quote"] = "改写教师不存在的原句"
    with pytest.raises(ValueError, match="task_anchor_not_in_user_request"):
        build_scoped_plan([legacy], topic)


def test_long_request_falls_back_to_exact_text_without_truncating_or_minting_ids():
    from services.task_scope import scoped_goals_schema, teacher_quote_choices

    topic = "额外上下文" * 241 + "。解释容器何时移除顶部元素"
    assert teacher_quote_choices(topic) == {}
    schema = scoped_goals_schema(topic, use_quote_ids=True)["items"]["properties"]
    assert "task_quote" in schema["requirements"]["items"]["properties"]
    assert "task_quote_id" not in schema["requirements"]["items"]["properties"]
    plan, scope = build_scoped_plan([scoped_goal()], topic)
    anchor = scope["requirement_anchors"][0]
    assert topic[anchor["start"]:anchor["end"]] == anchor["task_quote"]
    assert plan["goals"]


def test_single_edge_scope_rejects_assumed_iteration_and_preserves_explicit_batch_requests():
    teacher = "说明有向和无向添加分别写入哪些方向"
    raw = {"description": "邻接表更新", "scope": "requested", "kind": "material",
           "requirements": [{"question": "遍历边时如何写入邻接表", "task_quote": teacher}],
           "premises": [], "queries": ["邻接表边写入"]}
    with pytest.raises(ValueError, match="unrequested_edge_batch_assumption"):
        build_scoped_plan([raw], teacher)
    plan, _ = build_scoped_plan([raw], teacher + "，并说明遍历边时的更新")
    assert plan["goals"][0]["components"][0]["description"] == "遍历边时如何写入邻接表"
    raw["requirements"][0]["question"] = "添加一条边时分别如何写入邻接表"
    plan, _ = build_scoped_plan([raw], teacher)
    assert plan["goals"][0]["components"][0]["description"] == raw["requirements"][0]["question"]
