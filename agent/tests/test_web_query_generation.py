"""Synthetic query contracts; no provider quality or privacy certification."""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from services.model_budget import ModelBudgetExceeded
from services.query_plan import build_query_plan
from services.web_query_generation import (
    QueryRejected,
    generate_queries,
    query_input,
    validate_queries,
)
from services.web_retrieval import WebRetriever


def plan():
    return build_query_plan([{"description": "Explain Rust ownership", "kind": "material",
        "requirements": ["heapq usage", "borrowing rules"], "premises": [],
        "queries": ["secret-school internal@example.org"]}], "private original question")


def row(query="heapq heappush priority queue usage", ids=None):
    return {"query": query, "component_ids": ids or ["g1.c1"]}


def retriever():
    return WebRetriever(project_id="project", owner_id="owner", constraints={"allow_web_search": True})


@pytest.fixture
def configured(monkeypatch):
    from config import get_settings
    monkeypatch.setattr(get_settings(), "web_search_enabled", True)
    monkeypatch.setattr(get_settings(), "tavily_api_key", "synthetic")


def test_only_selected_components_and_goal_descriptions_enter_input():
    payload, key = query_input(plan(), ["g1"], ["g1.c1"])
    text = str(payload)
    assert "heapq usage" in text and "Rust ownership" in text
    assert "borrowing rules" not in text and "secret-school" not in text and "private original" not in text
    assert len(key) == 64


@pytest.mark.parametrize("secret", ["abc@example.org", "13812345678", "https://private.example/a",
    "C:\\Users\\teacher\\notes.pdf", "/home/alice/notes.pdf",
    "bda11bdf-d83b-7958-e1ca-98247e5e4310", "api_key=supersecret", "sk-123456789abcdefgh",
    "internal-notes.pdf", "postgres://user:pass@private/db", "AKIA1234567890ABCDEF"])
def test_known_sensitive_inputs_redacted_and_outputs_rejected(secret):
    p = plan()
    p["goals"][0]["description"] += " " + secret
    payload, _ = query_input(p, ["g1"], ["g1.c1"])
    assert secret not in str(payload) and "[REDACTED]" in str(payload)
    with pytest.raises(QueryRejected):
        validate_queries({"queries": [row("heapq " + secret)]}, ["g1.c1"])


def test_query_normalization_merges_component_bindings():
    assert validate_queries({"queries": [row("heapq   usage"), row("HEAPQ usage", ["g1.c2"])]},
                            ["g1.c1", "g1.c2"]) == [row("heapq usage", ["g1.c1", "g1.c2"])]


@pytest.mark.parametrize("response", [{}, {"queries": [row()] * 3}, {"queries": [row("x" * 501)]},
    {"queries": [row(ids=["g99.c1"])]}, {"queries": [row("[REDACTED] heapq")]},
    {"queries": [dict(row(), strategy="web")]}, {"queries": [row(" ")]}])
def test_invalid_model_queries_fail_closed(response):
    with pytest.raises(QueryRejected):
        validate_queries(response, ["g1.c1"])


@pytest.mark.asyncio
async def test_model_call_is_structured_bounded_and_supports_long_tail():
    payload, _ = query_input(plan(), ["g1"], ["g1.c2"])
    with patch("agents.llm_client.call_llm_structured", new=AsyncMock(
            return_value={"queries": [row("Rust borrowing rules", ["g1.c2"])]})) as llm:
        result = await generate_queries(payload, ["g1.c2"])
    assert result[0]["query"] == "Rust borrowing rules"
    args = llm.await_args.kwargs
    assert args["max_attempts"] == 1 and args["max_tokens"] == 1024 and args["temperature"] == 0
    assert args["routing_key"] == "knowledge"


@pytest.mark.asyncio
@pytest.mark.parametrize("constraints", [{}, {"knowledge_scope": "selected_materials", "allow_web_search": True}])
async def test_no_permission_means_no_model_or_search(configured, constraints):
    web = retriever()
    web.constraints = constraints
    with (patch("services.web_query_generation.generate_queries", new=AsyncMock()) as generate,
          patch.object(web, "_post", new=AsyncMock()) as post):
        result = await web.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
    assert result["status"] == "disabled"
    generate.assert_not_awaited()
    post.assert_not_awaited()


@pytest.mark.asyncio
async def test_cache_and_concurrent_calls_share_generation(configured):
    web = retriever()
    with patch("services.web_query_generation.generate_queries", new=AsyncMock(return_value=[])) as generate:
        results = await asyncio.gather(*(web.retrieve(plan(), ["g1"], component_ids=["g1.c1"]) for _ in range(2)))
    assert generate.await_count == 1
    assert results[0]["reason"] == "no_public_query" and results[1]["query_generation"]["cache_hit"]


@pytest.mark.asyncio
async def test_two_generation_attempts_are_shared(configured):
    web = retriever()
    with patch("services.web_query_generation.generate_queries", new=AsyncMock(return_value=[])) as generate:
        await web.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
        await web.retrieve(plan(), ["g1"], component_ids=["g1.c2"])
        result = await web.retrieve(plan(), ["g1"], component_ids=["g1.c1", "g1.c2"])
    assert generate.await_count == 2 and result["status"] == "budget_exceeded"


@pytest.mark.asyncio
@pytest.mark.parametrize("error,reason,status", [
    (QueryRejected("invalid"), "web_query_rejected", "unavailable"),
    (TimeoutError(), "web_query_generation_failed", "unavailable"),
    (RuntimeError("sensitive error text"), "web_query_generation_failed", "unavailable"),
    (ModelBudgetExceeded("limit"), "budget_exceeded", "budget_exceeded")])
async def test_failure_latches_without_search_or_raw_diagnostics(configured, error, reason, status):
    web = retriever()
    with (patch("services.web_query_generation.generate_queries", new=AsyncMock(side_effect=error)) as generate,
          patch.object(web, "_post", new=AsyncMock()) as post):
        first = await web.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
        second = await web.retrieve(plan(), ["g1"], component_ids=["g1.c2"])
    assert first["reason"] == reason and second["status"] == status
    assert "sensitive error text" not in str(first)
    assert generate.await_count == 1
    post.assert_not_awaited()


@pytest.mark.asyncio
async def test_expired_deadline_does_not_generate(configured):
    web = retriever()
    web.deadline = 0
    with patch("services.web_query_generation.generate_queries", new=AsyncMock()) as generate:
        result = await web.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
    assert result["status"] == "budget_exceeded"
    generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_provider_and_invalid_components_never_generate(configured, monkeypatch):
    from config import get_settings
    with patch("services.web_query_generation.generate_queries", new=AsyncMock()) as generate:
        monkeypatch.setattr(get_settings(), "tavily_api_key", "")
        result = await retriever().retrieve(plan(), ["g1"], component_ids=["g1.c1"])
        assert result["status"] == "disabled"
        monkeypatch.setattr(get_settings(), "tavily_api_key", "synthetic")
        result = await retriever().retrieve(plan(), ["g1"], component_ids=["g99.c1"])
        assert result["reason"] == "web_query_rejected"
    generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_rejected_model_response_is_hashed_not_echoed(configured):
    with patch("agents.llm_client.call_llm_structured", new=AsyncMock(
            return_value={"queries": [row("contact private@example.org")]})):
        result = await retriever().retrieve(plan(), ["g1"], component_ids=["g1.c1"])
    assert result["reason"] == "web_query_rejected"
    assert len(result["query_generation"]["rejected_response_sha256"]) == 64
    assert "private@example.org" not in str(result)


@pytest.mark.asyncio
async def test_smoke_limit_restricts_generation_before_search(configured):
    web = WebRetriever(project_id="project", owner_id="owner", constraints={"allow_web_search": True}, query_limit=1)
    with (patch("services.web_query_generation.generate_queries", new=AsyncMock(return_value=[
            row(), row("heapq heappop example")])) as generate,
          patch.object(web, "_post", new=AsyncMock()) as post):
        result = await web.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
    assert generate.await_args.kwargs["max_queries"] == 1
    assert result["reason"] == "web_query_rejected"
    post.assert_not_awaited()


def test_large_input_is_rejected_without_truncating():
    p = plan()
    p["goals"][0]["description"] = "x" * 6001
    with pytest.raises(QueryRejected, match="query_input_too_large"):
        query_input(p, ["g1"], ["g1.c1"])
