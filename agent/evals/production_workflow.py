"""Use the same per-workflow LLM budget as production generation services."""

import math


def frozen_workflow_limits(profile):
    limits = profile.get("workflow_budget") if isinstance(profile, dict) else None
    if (not isinstance(limits, dict) or set(limits) != {"max_tokens", "max_cost_usd"}
            or type(limits["max_tokens"]) is not int or limits["max_tokens"] <= 0
            or type(limits["max_cost_usd"]) not in {int, float}
            or not math.isfinite(limits["max_cost_usd"]) or limits["max_cost_usd"] <= 0):
        raise ValueError("Valid frozen production workflow limits required")
    return limits


def validate_frozen_limits(settings, profile):
    expected = {"max_tokens": settings.llm_request_max_tokens,
                "max_cost_usd": settings.llm_request_max_cost_usd}
    if frozen_workflow_limits(profile) != expected:
        raise ValueError("Frozen workflow limits differ from production settings")


async def invoke_with_production_budget(graph, initial_state, config):
    from services.generate_service import _workflow_llm_budget

    with _workflow_llm_budget() as budget:
        state = await graph.ainvoke(initial_state, config)
    return state, {"max_tokens": budget.max_tokens, "max_cost_usd": budget.max_cost_usd,
                   "used_tokens": budget.used_tokens, "input_tokens": budget.input_tokens,
                   "output_tokens": budget.output_tokens, "used_cost_usd": budget.used_cost_usd,
                   "exceeded": budget.exceeded}
