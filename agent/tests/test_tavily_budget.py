import json
from decimal import Decimal

import httpx
import pytest

from evals.cny_budget import CNYAuthorization
from evals.tavily_budget import GuardedTavilyTransport, TavilyRequestBudget, model_allowance
from services.model_budget import ModelBudgetExceeded

QUERY = "breadth-first search algorithm explanation prerequisites pseudocode"


def search():
    return {"query": QUERY, "search_depth": "basic", "max_results": 5,
            "include_answer": False, "include_raw_content": False, "auto_parameters": False, "include_usage": True}


def extract():
    return {"urls": ["https://example.edu/bfs"], "extract_depth": "basic", "format": "markdown",
            "include_images": False, "include_usage": True}


def gate(tmp_path):
    authorization = CNYAuthorization(tmp_path / "global.sqlite3")
    return TavilyRequestBudget(tmp_path / "web.json", authorization=authorization, allowed_query=QUERY)


def test_two_credits_and_model_sub_budget_never_exceed_combined_ceiling(tmp_path):
    budget = gate(tmp_path)
    budget.reserve("search", search())
    budget.reserve("extract", extract())
    assert budget.authorization.snapshot()["reserved_upper_cny"] == .16
    assert Decimal("0.16") + model_allowance(Decimal("0.35")) == Decimal("0.35")
    with pytest.raises(ModelBudgetExceeded):
        budget.reserve("search", search())
    assert len(budget.requests) == 2 and budget.stopped
    assert all(not r.get("usage_complete") for r in budget.requests)


@pytest.mark.parametrize("value", ["0.16", "0", "NaN", "Infinity", "0.350000001"])
def test_invalid_combined_limits_fail_before_any_provider_setup(value):
    with pytest.raises(ValueError):
        model_allowance(Decimal(value))


@pytest.mark.parametrize("change", ["advanced", "private_query", "auto", "raw", "extra_parameter"])
def test_unpriced_search_shape_is_not_reserved_or_sent(tmp_path, change):
    budget = gate(tmp_path)
    payload = search()
    if change == "advanced":
        payload["search_depth"] = "advanced"
    elif change == "private_query":
        payload["query"] = "private teacher document text"
    elif change == "auto":
        payload["auto_parameters"] = True
    elif change == "raw":
        payload["include_raw_content"] = True
    else:
        payload["unreviewed_feature"] = True
    with pytest.raises(ValueError):
        budget.reserve("search", payload)
    assert budget.authorization.snapshot()["reserved_upper_cny"] == 0
    assert budget.requests == []


def test_extract_cannot_exceed_one_basic_credit_envelope(tmp_path):
    budget = gate(tmp_path)
    budget.reserve("search", search())
    payload = extract()
    payload["urls"] = [f"https://example.edu/{i}" for i in range(6)]
    with pytest.raises(ValueError):
        budget.reserve("extract", payload)
    assert budget.authorization.snapshot()["reserved_upper_cny"] == .08


@pytest.mark.asyncio
async def test_transport_reserves_durably_before_http_and_does_not_store_auth_headers(tmp_path):
    budget = gate(tmp_path)
    sent = []

    def handler(request):
        sent.append(request)
        assert budget.authorization.snapshot()["reserved_upper_cny"] == .08 * len(sent)
        saved = json.loads(budget.path.read_text(encoding="utf-8"))
        assert len(saved["requests"]) == len(sent)
        return httpx.Response(200, json={"results": [], "usage": {"credits": 1}})

    transport = GuardedTavilyTransport(budget, transport=httpx.MockTransport(handler))
    try:
        for op, payload in (("search", search()), ("extract", extract())):
            async with httpx.AsyncClient(transport=transport) as client:
                response = await client.post(f"https://api.tavily.com/{op}", json=payload,
                                             headers={"Authorization": "Bearer synthetic-secret"})
                budget.record_returned(op, response.json())
    finally:
        await transport.finish()
    assert len(sent) == 2
    assert "synthetic-secret" not in budget.path.read_text(encoding="utf-8")
    assert all(r["usage_complete"] for r in budget.requests)


@pytest.mark.asyncio
async def test_stage_balance_failure_never_reaches_http(tmp_path):
    budget = gate(tmp_path)
    budget.authorization.reserve("development", 9.95, "existing")
    sent = []
    transport = GuardedTavilyTransport(budget, transport=httpx.MockTransport(lambda request: sent.append(request)))
    try:
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(ModelBudgetExceeded):
                await client.post("https://api.tavily.com/search", json=search())
    finally:
        await transport.finish()
    assert not sent and budget.stopped


@pytest.mark.asyncio
async def test_timeout_retains_fixed_charge_and_blocks_next_request(tmp_path):
    budget = gate(tmp_path)
    sent = []

    def timeout(request):
        sent.append(request)
        raise httpx.ReadTimeout("synthetic", request=request)

    transport = GuardedTavilyTransport(budget, transport=httpx.MockTransport(timeout))
    try:
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(httpx.ReadTimeout):
                await client.post("https://api.tavily.com/search", json=search())
            with pytest.raises(ModelBudgetExceeded):
                await client.post("https://api.tavily.com/extract", json=extract())
    finally:
        await transport.finish()
    assert len(sent) == 1 and budget.authorization.snapshot()["reserved_upper_cny"] == .08
    assert budget.requests[0]["status"] == "reserved_usage_unknown"


@pytest.mark.parametrize("credits", [float("nan"), 2, "unknown", True])
def test_invalid_supplier_usage_requires_review_and_cannot_release_reservation(tmp_path, credits):
    budget = gate(tmp_path)
    budget.reserve("search", search())
    with pytest.raises(ModelBudgetExceeded):
        budget.record_returned("search", {"usage": {"credits": credits}})
    saved = json.loads(budget.path.read_text(encoding="utf-8"))
    assert saved["stopped"] and saved["requests"][0]["status"] == "unexpected_supplier_usage_requires_review"
    assert saved["requests"][0]["usage"] is None
    assert budget.authorization.snapshot()["reserved_upper_cny"] == .08
