from unittest.mock import AsyncMock
from types import SimpleNamespace
import pytest
from scripts.acceptance_material_rag import ReservedBudget, AcceptanceBudgetError


@pytest.mark.asyncio
async def test_budget_rejects_request_before_provider_and_does_not_refund_failed_io(tmp_path):
    budget = ReservedBudget(tmp_path / "ledger.json", 0.001)
    call = AsyncMock()
    with pytest.raises(AcceptanceBudgetError):
        await budget.call("generation", call, {"messages": [], "max_tokens": 8192})
    call.assert_not_awaited()
    budget.limit = 1
    call.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        await budget.call("generation", call, {"messages": [], "max_tokens": 32})
    assert budget.reserved > 0
    assert budget.requests[0]["status"] == "failed"
    with pytest.raises(AcceptanceBudgetError):
        ReservedBudget(tmp_path / "ledger.json", 5)


@pytest.mark.asyncio
async def test_output_cap_is_bounded_and_ledger_has_no_prompt_or_key(tmp_path):
    budget = ReservedBudget(tmp_path / "ledger.json", 5)
    call = AsyncMock(return_value=SimpleNamespace(usage=SimpleNamespace(prompt_tokens=5, completion_tokens=3)))
    await budget.call("generation", call, {"messages": [{"content": "private material"}], "max_tokens": 32768})
    assert call.call_args.kwargs["max_tokens"] == 8192
    assert call.call_args.kwargs["extra_body"]["thinking"]["type"] == "disabled"
    assert "private material" not in budget.path.read_text()
