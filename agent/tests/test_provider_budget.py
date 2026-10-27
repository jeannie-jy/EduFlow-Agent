from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from evals.cny_budget import CNYAuthorization
from evals.provider_budget import AuthorizedProviderBudget
from services.model_budget import ModelBudgetExceeded


def budget(tmp_path):
    ledger = CNYAuthorization(tmp_path / "global.sqlite3")
    return AuthorizedProviderBudget(tmp_path / "local.json", 1, authorization=ledger,
                                    stage="development", pricing_checked=datetime.now(UTC).date().isoformat())


@pytest.mark.asyncio
async def test_complete_response_keeps_original_upper_and_links_usage_before_reuse(tmp_path):
    b = budget(tmp_path)
    response = SimpleNamespace(model="deepseek-flash", id="response", usage=SimpleNamespace(prompt_tokens=100,
                                completion_tokens=10, total_tokens=110))
    await b.call("generation", AsyncMock(return_value=response), {"model": "deepseek-v4-flash", "messages": [], "max_tokens": 100})
    row = b.requests[0]
    assert row["upper_cny"] > row["confirmed_upper_cny"] == .00042
    assert b.reserved == .00042
    assert row["authorization_request_id"]
    assert b.authorization.snapshot()["confirmed_usage_settlement_count"] == 1


@pytest.mark.asyncio
async def test_missing_usage_and_failed_io_are_not_refunded(tmp_path):
    b = budget(tmp_path)
    await b.call("generation", AsyncMock(return_value=SimpleNamespace(usage=None)), {"model": "deepseek-flash", "messages": []})
    assert b.requests[0]["settlement_status"] == "unknown_usage_full_reservation_retained"
    with pytest.raises(TimeoutError):
        await b.call("generation", AsyncMock(side_effect=TimeoutError()), {"model": "deepseek-flash", "messages": []})
    assert b.authorization.snapshot()["confirmed_usage_settlement_count"] == 0
    assert b.reserved == sum(row["upper_cny"] for row in b.requests)


@pytest.mark.asyncio
async def test_unpriced_served_model_stops_and_preserves_upper(tmp_path):
    b = budget(tmp_path)
    response = SimpleNamespace(model="unpriced", usage=SimpleNamespace(prompt_tokens=100, completion_tokens=10, total_tokens=110))
    with pytest.raises(ModelBudgetExceeded):
        await b.call("generation", AsyncMock(return_value=response), {"model": "deepseek-flash", "messages": []})
    assert b.authorization.snapshot()["confirmed_usage_settlement_count"] == 0
    assert b.reserved == b.requests[0]["upper_cny"]
    provider = AsyncMock()
    with pytest.raises(ModelBudgetExceeded):
        await b.call("generation", provider, {"model": "deepseek-flash", "messages": []})
    provider.assert_not_awaited()


@pytest.mark.asyncio
async def test_formal_budget_preserves_expanded_structured_retry_limit(tmp_path):
    authorization = CNYAuthorization(tmp_path / "formal-global.sqlite3")
    b = AuthorizedProviderBudget(tmp_path / "formal-local.json", 1, authorization=authorization,
        stage="candidate", pricing_checked=datetime.now(UTC).date().isoformat(), max_output_tokens=32768)
    response = SimpleNamespace(model="deepseek-flash", id="retry-response",
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=12000, total_tokens=12100))
    provider = AsyncMock(return_value=response)
    await b.call("generation", provider, {"model": "deepseek-v4-flash", "messages": [], "max_tokens": 16384})
    assert provider.await_args.kwargs["max_tokens"] == 16384
    assert b.requests[0]["output_tokens"] == 12000
    assert b.requests[0]["confirmed_upper_cny"] == .1443


@pytest.mark.asyncio
async def test_refused_large_request_latches_stop_even_if_next_request_would_fit(tmp_path):
    b = budget(tmp_path)
    provider = AsyncMock()
    with pytest.raises(ModelBudgetExceeded):
        await b.call("generation", provider, {"model": "deepseek-flash", "messages": ["x" * 400000]})
    assert b.stopped and b.requests == []
    with pytest.raises(ModelBudgetExceeded):
        await b.call("embedding", provider, {"model": "text-embedding-v4", "input": "tiny"})
    provider.assert_not_awaited()
