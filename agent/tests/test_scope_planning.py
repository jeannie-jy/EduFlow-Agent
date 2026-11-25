import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from services.model_budget import ModelBudgetExceeded
from services.scope_planning import (
    protected_requirements,
    resolve_scope,
    retains_protected_requirements,
)
from services.task_scope import build_scoped_plan


def test_shared_teacher_clause_retains_every_supported_question_in_repair_feedback():
    quote = "说明容器比较、取出和更新三个问题"
    descriptions = ["比较什么", "何时取出", "何时更新"]
    plan = {"query_plan": {"goals": [{"kind": "material", "components": [
        {"component_id": f"g1.c{index}", "description": question, "role": "required_fact"}
        for index, question in enumerate(descriptions, 1)]}]}, "task_scope": {"requirement_anchors": [
            {"component_id": f"g1.c{index}", "task_quote": quote} for index in range(1, 4)]}}
    receipt = {"response": {"components": [{"component_id": f"g1.c{index}", "verdict": "supported"}
                                            for index in range(1, 4)]}}
    protected = protected_requirements(plan, receipt)
    assert [item["prior_planner_question"] for item in protected] == descriptions
    assert {item["task_quote"] for item in protected} == {quote}
    receipt["response"]["components"][1]["verdict"] = "unsupported"
    assert [item["prior_planner_question"] for item in protected_requirements(plan, receipt)] == [descriptions[0], descriptions[2]]


def test_expanding_teacher_quote_preserves_question_but_not_deleted_sibling():
    plan = {"query_plan": {"goals": [{"kind": "material", "components": [
        {"component_id": f"g1.c{i}", "description": q, "role": "required_fact"}
        for i, q in enumerate(["比较什么", "何时更新"], 1)]}]},
        "task_scope": {"requirement_anchors": [
            {"component_id": f"g1.c{i}", "task_quote": "请说明比较对象和更新条件。"} for i in (1, 2)]}}
    protected = [{"task_quote": "说明比较对象和更新条件", "prior_kind": "material",
                  "prior_planner_question": q} for q in ["比较什么", "何时更新"]]
    assert retains_protected_requirements(plan, protected)
    plan["query_plan"]["goals"][0]["components"].pop()
    assert not retains_protected_requirements(plan, protected)
    plan["query_plan"]["goals"][0]["kind"] = "model"
    assert not retains_protected_requirements(plan, protected[:1])


def saved_failure():
    path = Path(__file__).parents[1] / "evals/datasets/teaching_development_retest_20261028_followup/scope-diagnostic.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    raw = {"objectives": data["generated_objectives"], "outline": data["generated_outline"],
           "query_goals": data["generated_query_goals"], "estimated_total_frames": 10}
    repaired = deepcopy(raw)
    for goal in repaired["query_goals"]:
        goal["requirements"] = goal["requirements"][:1]
    repaired["outline"] = [{"title": "比较对象与交换条件", "key_points": data["generated_objectives"]}]
    accepted = {"plan_verdict": "supported", "reason": "保留两个原始问题", "components": [
        {"component_id": cid, "verdict": "supported", "reason": "教师要求"} for cid in ("g1.c1", "g2.c1")]}

    def normalize(candidate):
        candidate = deepcopy(candidate)
        candidate["query_plan"], candidate["task_scope"] = build_scoped_plan(candidate.pop("query_goals"), data["teacher_request"])
        return candidate
    return data["teacher_request"], raw, repaired, data["scope_review_response"], accepted, normalize


@pytest.mark.asyncio
async def test_recorded_scope_veto_can_be_repaired_once_and_reviewed_again():
    topic, raw, repaired, rejected, accepted, normalize = saved_failure()
    review = AsyncMock(side_effect=[rejected, accepted])
    repair = AsyncMock(return_value=repaired)
    plan, failure = await resolve_scope(topic, raw, normalize=normalize, review=review, replan=repair)
    assert failure is None and review.await_count == 2 and repair.await_count == 1
    assert raw["query_goals"][0]["requirements"][1]["question"]  # original evidence untouched
    trace = plan["scope_replanning"]
    assert trace["stop_reason"] == "scope_accepted_after_repair"
    assert trace["attempts"][0]["review"]["response"] == rejected
    assert not trace["semantic_alignment_verified"]
    assert len(repair.await_args.args[2]) == 2


@pytest.mark.asyncio
async def test_repeated_veto_returns_terminal_result_without_looping():
    topic, raw, _, rejected, _, normalize = saved_failure()
    repair = AsyncMock(return_value=deepcopy(raw))
    review = AsyncMock(return_value=rejected)
    plan, failure = await resolve_scope(topic, raw, normalize=normalize, review=review, replan=repair)
    assert failure["code"] == "task_scope_review_rejected"
    assert plan["scope_replanning"]["repair_attempts"] == 1
    assert review.await_count == 2 and repair.await_count == 1


@pytest.mark.asyncio
async def test_repair_cannot_delete_an_already_supported_teacher_question():
    topic, raw, repaired, rejected, _, normalize = saved_failure()
    repaired["query_goals"].pop()
    review = AsyncMock(return_value=rejected)
    _, failure = await resolve_scope(topic, raw, normalize=normalize, review=review, replan=AsyncMock(return_value=repaired))
    assert failure["code"] == "scope_repair_dropped_required_question"
    assert review.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["review", "repair"])
async def test_budget_failure_does_not_schedule_additional_provider_calls(phase):
    topic, raw, _, rejected, _, normalize = saved_failure()
    review = AsyncMock(side_effect=ModelBudgetExceeded("private error text")) if phase == "review" else AsyncMock(return_value=rejected)
    repair = AsyncMock(side_effect=ModelBudgetExceeded("private error text"))
    plan, failure = await resolve_scope(topic, raw, normalize=normalize, review=review, replan=repair)
    assert failure["code"] == "budget_exceeded"
    assert "private error text" not in json.dumps(plan)
    if phase == "review":
        repair.assert_not_awaited()
    assert review.await_count == 1


@pytest.mark.asyncio
async def test_invalid_review_is_terminal_instead_of_authorizing_a_rewrite():
    topic, raw, _, _, _, normalize = saved_failure()
    repair = AsyncMock()
    _, failure = await resolve_scope(topic, raw, normalize=normalize, review=AsyncMock(return_value={}), replan=repair)
    assert failure["code"] == "scope_review_failed"
    repair.assert_not_awaited()


@pytest.mark.asyncio
async def test_terminal_planning_failure_is_checkpointed_and_skips_downstream_nodes():
    from langgraph.checkpoint.memory import MemorySaver

    import agents.graph as graph_module

    knowledge, modules = AsyncMock(), AsyncMock()
    async def planner(_state):
        return {"planning_failure": {"code": "task_scope_review_rejected"}, "status": "failed",
                "teaching_plan": {"scope_replanning": {"status": "rejected"}}}
    with patch.multiple(graph_module, _planner_node=planner, _knowledge_node=knowledge, _modules_node=modules):
        graph = graph_module.build_graph(checkpointer=MemorySaver())
        config = {"configurable": {"thread_id": "scope-refusal"}}
        result = await graph.ainvoke({"workflow_entry": "planner"}, config)
        stored = await graph.aget_state(config)
    assert result["status"] == "failed" and stored.values["planning_failure"]
    knowledge.assert_not_awaited()
    modules.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_code,event_code", [("task_scope_review_rejected", "TASK_SCOPE_UNVERIFIED"),
                                                    ("budget_exceeded", "PLANNING_BUDGET_EXCEEDED")])
async def test_finalizer_persists_refusal_and_emits_error_without_done(failure_code, event_code):
    from services.generate_service import _finalize_done

    state = SimpleNamespace(values={"planning_failure": {"code": failure_code},
        "teaching_plan": {"scope_replanning": {"status": "rejected"}}, "selected_modules": ["frames"]})
    with patch("services.generate_service._persist_module_result", new=AsyncMock()) as persist:
        events = [e async for e in _finalize_done(state, "project")]
    persist.assert_awaited_once()
    assert persist.await_args.kwargs["teaching_plan"]["scope_replanning"]["status"] == "rejected"
    assert [e["event"] for e in events] == ["error"]
    assert event_code in events[0]["data"]


@pytest.mark.asyncio
async def test_initial_planner_budget_stop_never_schedules_scope_review_or_repair():
    from agents.nodes import planner_node

    with patch("agents.nodes.call_llm_structured", new=AsyncMock(side_effect=ModelBudgetExceeded("private"))) as model:
        result = await planner_node({"user_input": "解释比较对象", "constraints": {"knowledge_scope": "selected_materials"}})
    assert result["planning_failure"]["code"] == "budget_exceeded"
    assert model.await_count == 1


def test_accepted_retry_clears_only_stale_planning_error():
    from services.project_persistence import merge_dsl_snapshot

    snapshot = {"module_errors": {"planning": "old", "video": "keep"}}
    result = merge_dsl_snapshot(snapshot, teaching_plan={"scope_replanning": {"status": "advisory_accepted"}}, module_errors={})
    assert result["module_errors"] == {"video": "keep"}
    assert snapshot["module_errors"]["planning"] == "old"


@pytest.mark.asyncio
async def test_recorded_bfs_review_disagreement_can_narrow_phrases_but_preserve_teacher_questions():
    path = Path(__file__).parents[1] / "evals/datasets/teaching_enablement_retest_20261028/selected-diagnostic.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    case = next(c for c in saved["cases"] if c["case_id"] == "retest_bfs_discovery")
    first = case["scope_replanning"]["attempts"][0]
    candidate = first["candidate"]
    anchors = {a["component_id"]: a["task_quote"] for a in candidate["task_scope"]["requirement_anchors"]}
    raw = {"objectives": candidate["objectives"], "outline": candidate["outline"], "query_goals": [
        {"description": g["description"], "kind": g["kind"], "scope": "requested", "queries": g["queries"],
         "requirements": [{"question": c["description"], "task_quote": anchors[c["component_id"]]}
                          for c in g["components"]], "premises": []} for g in candidate["query_plan"]["goals"]]}
    corrected = deepcopy(raw)
    corrected["query_goals"][0]["requirements"] = corrected["query_goals"][0]["requirements"][1:]
    corrected["query_goals"][1]["requirements"] = corrected["query_goals"][1]["requirements"][:1]
    corrected["outline"] = [{"title": "处理顺序与首次发现", "key_points": ["队列的处理先后", "颜色与入队先后"]}]
    final = {"plan_verdict": "supported", "reason": "仅保留两个原始问题", "components": [
        {"component_id": cid, "verdict": "supported", "reason": "保留原问题"} for cid in ("g1.c1", "g2.c1")]}

    def normalize(value):
        value = deepcopy(value)
        value["query_plan"], value["task_scope"] = build_scoped_plan(value.pop("query_goals"), case["teacher_request"])
        return value

    review = AsyncMock(side_effect=[first["review"]["response"], final])
    repaired, failure = await resolve_scope(case["teacher_request"], raw, normalize=normalize,
                                           review=review, replan=AsyncMock(return_value=corrected))
    assert failure is None and review.await_count == 2
    assert len(repaired["query_plan"]["goals"][0]["components"]) == 1
    assert len(repaired["task_scope"]["requirement_anchors"]) == 2


@pytest.mark.asyncio
async def test_exact_safe_anchor_error_is_sent_to_repair_instead_of_generic_contract_failure():
    topic, raw, repaired, _, accepted, normalize = saved_failure()
    raw["query_goals"][0]["requirements"][0]["task_quote"] = "a fabricated anchor"
    repair = AsyncMock(return_value=repaired)
    _, failure = await resolve_scope(topic, raw, normalize=normalize, review=AsyncMock(return_value=accepted), replan=repair)
    assert failure is None
    assert repair.await_args.args[1] == {"code": "task_anchor_not_in_user_request"}
