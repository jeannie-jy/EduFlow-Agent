from types import SimpleNamespace

import pytest

from evals.production_workflow import invoke_with_production_budget, validate_frozen_limits
from services.telemetry import LLMBudgetExceededError, charge_llm_budget, llm_budget_limits_scope


def test_frozen_limits_checked_before_execution():
    settings = SimpleNamespace(llm_request_max_tokens=10, llm_request_max_cost_usd=1)
    validate_frozen_limits(settings, {"workflow_budget": {"max_tokens": 10, "max_cost_usd": 1}})
    for profile in (None, {}, {"workflow_budget": {"max_tokens": 20, "max_cost_usd": 1}}):
        with pytest.raises(ValueError, match="[Ff]rozen.*[Ll]imits|frozen production workflow limits"):
            validate_frozen_limits(settings, profile)


@pytest.mark.asyncio
async def test_eval_inherits_production_limits_and_records_usage_without_a_model():
    async def invoke(state, config):
        charge_llm_budget(7, .001, input_tokens=5, output_tokens=2)
        return {"state": state, "config": config}

    with llm_budget_limits_scope(10, 1):
        state, budget = await invoke_with_production_budget(SimpleNamespace(ainvoke=invoke), {"topic": "synthetic"}, {})
    assert state["state"]["topic"] == "synthetic"
    assert budget["max_tokens"] == 10 and budget["max_cost_usd"] == 1
    assert budget["used_tokens"] == 7 and budget["input_tokens"] == 5 and not budget["exceeded"]


@pytest.mark.asyncio
async def test_production_budget_failure_is_not_reset_or_hidden():
    async def invoke(state, config):
        charge_llm_budget(11, 0)
        return state

    with llm_budget_limits_scope(10, 1), pytest.raises(LLMBudgetExceededError):
        await invoke_with_production_budget(SimpleNamespace(ainvoke=invoke), {}, {})
