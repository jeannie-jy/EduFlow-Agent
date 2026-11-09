"""Use the same per-workflow LLM budget as production generation services."""


def validate_frozen_limits(settings, profile):
    expected = {"max_tokens": settings.llm_request_max_tokens,
                "max_cost_usd": settings.llm_request_max_cost_usd}
    if not isinstance(profile, dict) or profile.get("workflow_budget") != expected:
        raise ValueError("Frozen workflow limits differ from production settings")


async def invoke_with_production_budget(graph, initial_state, config):
    from services.generate_service import _workflow_llm_budget

    with _workflow_llm_budget() as budget:
        state = await graph.ainvoke(initial_state, config)
    return state, {"max_tokens": budget.max_tokens, "max_cost_usd": budget.max_cost_usd,
                   "used_tokens": budget.used_tokens, "input_tokens": budget.input_tokens,
                   "output_tokens": budget.output_tokens, "used_cost_usd": budget.used_cost_usd,
                   "exceeded": budget.exceeded}
