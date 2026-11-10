"""Replay a recorded pre-review false rejection without supplier calls."""

import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from services.scope_planning import (
    protected_requirements,
    resolve_scope,
    retains_protected_requirements,
)


def fixture():
    p = Path(__file__).parents[1] / "evals/datasets/evidence_scope_anchor_20261110/regression.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    return data["repaired"], protected_requirements(data["initial"], data["initial_review"])


def test_recorded_unchanged_questions_with_shorter_bound_quotes_can_reach_review():
    plan, protected = fixture()
    before = deepcopy(plan)
    assert retains_protected_requirements(plan, protected)
    assert plan == before  # Permission to re-review, not a rewrite or acceptance.


@pytest.mark.parametrize("change", ["question", "kind", "missing", "empty", "unrelated"])
def test_shorter_quotes_cannot_hide_changed_or_missing_protected_questions(change):
    plan, protected = fixture()
    goal = plan["query_plan"]["goals"][0]
    if change == "question":
        goal["components"][1]["description"] = "An unrelated question"
    elif change == "kind":
        goal["kind"] = "simulation"
    elif change == "missing":
        goal["components"].pop(1)
    else:
        for anchor in plan["task_scope"]["requirement_anchors"]:
            if anchor["component_id"] == "g1.c2":
                anchor["task_quote"] = "" if change == "empty" else "unrelated quote"
    assert not retains_protected_requirements(plan, protected)


@pytest.mark.asyncio
async def test_recorded_anchor_change_reaches_fresh_review_without_auto_acceptance():
    p = Path(__file__).parents[1] / "evals/datasets/evidence_scope_anchor_20261110/regression.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    rows = data["initial_review"]["response"]["components"]
    ids = {c["component_id"] for g in data["repaired"]["query_plan"]["goals"] for c in g["components"]}
    second = {"plan_verdict": "unsupported", "reason": "受控拒绝仍须保留", "missing_requirements": [],
              "components": [deepcopy(r) for r in rows if r["component_id"] in ids]}
    second["components"][-1].update(scope_kind="delivery_control", task_relation="explicit", necessity="")
    review = AsyncMock(side_effect=[data["initial_review"]["response"], second])
    replan = AsyncMock(return_value=data["repaired"])
    teacher = max((a["task_quote"] for a in data["initial"]["task_scope"]["requirement_anchors"]), key=len)
    _, failure = await resolve_scope(teacher, data["initial"], normalize=deepcopy,
                                     review=review, replan=replan)
    assert review.await_count == 2 and replan.await_count == 1
    assert failure["code"] == "task_scope_review_rejected"
