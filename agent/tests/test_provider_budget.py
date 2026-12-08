from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from openai import APIStatusError

from evals.cny_budget import CNYAuthorization
from evals.provider_budget import AuthorizedProviderBudget
from services.model_budget import ModelBudgetExceeded


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 402, 403])
async def test_fatal_provider_error_stops_without_more_calls_or_secret_logging(tmp_path, status):
    import json

    from services.llm_gateway import ProviderUnavailableError

    b = budget(tmp_path)
    response = httpx.Response(status, request=httpx.Request("POST", "https://api.deepseek.com/v1/chat/completions"))
    error = APIStatusError("PRIVATE PROVIDER BODY", response=response, body={"error": "PRIVATE PROVIDER BODY"})
    call = AsyncMock(side_effect=error)
    kwargs = {"model": "deepseek-flash", "messages": [], "max_tokens": 100}
    with pytest.raises(APIStatusError):
        await b.call("generation", call, kwargs)
    reserved = b.authorization.snapshot()["reserved_upper_cny"]
    with pytest.raises(ProviderUnavailableError):
        await b.call("generation", call, kwargs)
    call.assert_awaited_once()
    assert b.provider_stop["http_status"] == status
    assert b.stopped and not b.budget_stopped
    assert b.requests[0]["provider_failure"]["http_status"] == status
    assert b.authorization.snapshot()["reserved_upper_cny"] == reserved > 0
    assert "PRIVATE" not in json.dumps(b.requests)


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
    assert b.budget_stopped
    with pytest.raises(ModelBudgetExceeded):
        await b.call("embedding", provider, {"model": "text-embedding-v4", "input": "tiny"})
    provider.assert_not_awaited()
