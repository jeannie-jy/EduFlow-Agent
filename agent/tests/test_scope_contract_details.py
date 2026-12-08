from unittest.mock import AsyncMock

import pytest

from services.query_plan import build_query_plan
from services.scope_planning import resolve_scope


@pytest.mark.asyncio
@pytest.mark.parametrize("queries,code", [(["same", "same"], "duplicate_query_plan_component"),
                                        (["a", "b", "c"], "query_plan_list_budget")])
async def test_repair_receives_field_limits_and_still_stops_after_one_retry(queries, code):
    raw = [{"description": "范围问题", "kind": "material", "requirements": ["何时更新"],
            "premises": [], "queries": queries}]

    def normalize(candidate):
        build_query_plan(candidate["query_goals"], "说明何时更新")
        return candidate

    replan = AsyncMock(side_effect=lambda candidate, feedback, protected: candidate)
    review = AsyncMock()
    plan, failure = await resolve_scope("说明何时更新", {"query_goals": raw},
        normalize=normalize, review=review, replan=replan)
    assert failure["code"] == "task_scope_review_rejected"
    replan.assert_awaited_once()
    review.assert_not_called()
    feedback = replan.call_args.args[1]
    assert feedback == {"code": code, "contract_details": {
        "field": "queries", "minimum": 1, "maximum": 2, "actual_count": len(queries)}}
    assert plan["scope_replanning"]["attempts"][1]["contract_details"] == feedback["contract_details"]
