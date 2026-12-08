"""Controlled replay of a live failure; no model-quality assertion or paid I/O."""

import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from services.scope_planning import resolve_scope
from services.task_scope_review import scope_review_input
from services.teaching_evidence import digest


def recorded():
    path = Path(__file__).parents[1] / "evals/datasets/evidence_scope_presupposition_20261110/regression.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_scope_reviewer_sees_implementation_assumptions_outside_goal_titles():
    data = recorded()
    payload = scope_review_input(data["teacher_request"], data["failed_plan"])
    assert payload["teaching_plan"]["prerequisites"] == data["failed_plan"]["prerequisites"]
    assert payload["teaching_plan"]["risk_notes"] == data["failed_plan"]["risk_notes"]
    assert payload["teaching_plan"]["query_plan"] == data["failed_plan"]["query_plan"]
    assert data["available_source_quote"] == "if $0 == __FILE__"


@pytest.mark.parametrize("field", ["prerequisites", "risk_notes"])
def test_scope_review_binding_covers_changes_to_implementation_assumptions(field):
    data = recorded()
    before = digest(scope_review_input(data["teacher_request"], data["failed_plan"]))
    changed = deepcopy(data["failed_plan"])
    changed[field] = ["Different implementation assumption"]
    assert digest(scope_review_input(data["teacher_request"], changed)) != before


@pytest.mark.asyncio
async def test_controlled_assumption_veto_requires_one_repair_and_fresh_review():
    data = recorded()
    original = data["failed_plan"]
    repaired = deepcopy(original)
    repaired["prerequisites"] = ["条件语句的阅读"]
    repaired["risk_notes"] = ["仅依据来源解释，不声称实际执行"]
    goals = repaired["query_plan"]["goals"]
    goals[0]["components"][0]["description"] = "命令行分支的进入条件如何由源码表达"
    goals[0]["queries"] = ["命令行分支 进入条件 源码"]
    goals[1]["components"][0]["description"] = "命令行分支中的输入读取语句是什么"
    goals[1]["queries"] = ["输入读取语句 源码"]
    anchors = {a["component_id"]: a["task_quote"] for a in original["task_scope"]["requirement_anchors"]}

    def response(reject):
        return {"plan_verdict": "unsupported" if reject else "supported", "reason": "受控复核结论",
                "missing_requirements": [], "components": [
                    {"component_id": cid, "verdict": "uncertain" if reject and cid == "g1.c1" else "supported",
                     "reason": "受控复核，不作为实际模型质量证明", "scope_kind": "teaching_content",
                     "task_relation": "uncertain" if reject and cid == "g1.c1" else "explicit",
                     "teacher_quote": quote, "necessity": ""} for cid, quote in anchors.items()]}

    review = AsyncMock(side_effect=[response(True), response(False)])
    replan = AsyncMock(return_value=repaired)
    result, failure = await resolve_scope(data["teacher_request"], original,
                                         normalize=deepcopy, review=review, replan=replan)
    assert failure is None and review.await_count == 2 and replan.await_count == 1
    assert result["scope_replanning"]["repair_attempts"] == 1
    assert not result["scope_replanning"]["semantic_alignment_verified"]
    assert result["query_plan"]["goals"][0]["components"][0]["description"] == goals[0]["components"][0]["description"]
    assert original == data["failed_plan"]  # Retain the historical failure.
