from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from services.query_plan import build_query_plan
from services.web_retrieval import (
    WebRetriever,
    canonical_url,
    snapshot_sources,
    web_allowed,
)


def plan():
    return build_query_plan([{"description": "冒泡排序的时间复杂度", "kind": "material",
        "requirements": ["时间复杂度"], "premises": [], "queries": ["冒泡排序 私有学校秘密课件"]}], "教师需求")


def test_permissions_require_exact_boolean_and_strict_scope_always_wins():
    assert web_allowed({"allow_web_search": True})
    assert not web_allowed({})
    assert not web_allowed({"allow_web_search": "true"})
    assert not web_allowed({"allow_web_search": True, "knowledge_scope": "selected_materials"})


def test_termination_gap_reserves_executable_predicate_without_accepting_claims():
    from services.web_retrieval import focus_control_flow

    query = {"goals": [{"description": "Dijkstra 的执行步骤", "components": [
        {"component_id": "g1.c1", "description": "资料中算法的终止条件是什么"},
        {"component_id": "g1.c2", "description": "定义是什么"}]}]}
    rows = [{"content": "Dijkstra 算法终止时距离是正确的"},
            {"content": "void dijkstra() { while(!q.empty()){ process(); } }"}]
    assert focus_control_flow(rows, query, ["g1.c1"]) == [rows[1], rows[0]]
    assert focus_control_flow(rows, query, ["g1.c2"]) == rows
    assert all("validation_status" not in row for row in rows)
    other_algorithm = {"content": "void spfa() { while(!q.empty()) process(); }"}
    assert focus_control_flow([other_algorithm, *rows], query, ["g1.c1"])[0] == rows[1]


@pytest.mark.parametrize("url", ["http://example.com", "https://127.0.0.1/", "https://[::1]/", "https://localhost/",
    "https://a.internal/", "https://user:password@example.com/", "https://example.com:8080/", "https://example.com/?token=secret",
    "https://example.com\\@127.0.0.1/", "https://example.com/\nsecret"])
def test_unsafe_urls_are_rejected(url):
    with pytest.raises(ValueError):
        canonical_url(url)




def test_body_snapshots_are_exact_windows_and_stable_identities():
    body = "Bubble sort compares adjacent elements and swaps them when necessary. " * 40
    rows = snapshot_sources({"url": "https://example.edu/bubble#section", "raw_content": body}, "2026-10-27T00:00:00Z")
    assert len(rows) > 1
    for row in rows:
        snapshot = row["web_snapshot"]
        assert row["content"] == body[snapshot["start"]:snapshot["end"]]
        assert row["version"] == snapshot["document_sha256"]
    assert rows == snapshot_sources({"url": "https://example.edu/bubble", "raw_content": body}, "2026-10-27T00:00:00Z")
    with pytest.raises(ValueError):
        snapshot_sources({"url": "https://example.edu", "content": body}, "now")  # snippet is not raw_content


@pytest.mark.asyncio
async def test_strict_and_unconfigured_never_call_provider(monkeypatch):
    from config import get_settings
    monkeypatch.setattr(get_settings(), "web_search_enabled", True)
    monkeypatch.setattr(get_settings(), "tavily_api_key", "test-key")
    retriever = WebRetriever(project_id="project", owner_id="owner", constraints={"knowledge_scope": "selected_materials", "allow_web_search": True})
    with patch.object(retriever, "_post", new=AsyncMock(side_effect=AssertionError("external call"))) as post:
        result = await retriever.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
    assert result["status"] == "disabled" and post.await_count == 0


@pytest.mark.asyncio
async def test_search_extract_rerank_persist_and_duplicate_url_stop():
    settings = SimpleNamespace(web_search_enabled=True, tavily_api_key="test")
    retriever = WebRetriever(project_id="project", owner_id="owner", constraints={"allow_web_search": True})
    body = "Bubble sort compares adjacent elements and swaps them when necessary. " * 4
    async def post(operation, payload):
        if operation == "search":
            assert payload["include_answer"] is False
            return {"results": [{"url": "https://example.edu/bubble", "content": "irrelevant snippet"}]}
        return {"results": [{"url": "https://example.edu/bubble", "raw_content": body},
                            {"url": "https://127.0.0.1/", "raw_content": body}]}
    async def rank(_query, rows):
        return rows, {"status": "ok"}
    with (patch("services.web_retrieval.get_settings", return_value=settings),
          patch.object(retriever, "_post", new=AsyncMock(side_effect=post)) as calls,
          patch("services.web_retrieval.public_url", new=AsyncMock(side_effect=lambda value: value)),
          patch("services.web_retrieval.screen_pages", new=AsyncMock(side_effect=lambda pages: pages)),
          patch("services.local_reranker.rerank_candidates", new=AsyncMock(side_effect=rank)),
          patch("services.web_retrieval.persist_snapshots", new=AsyncMock()) as persist):
        first = await retriever.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
        second = await retriever.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
    assert first["status"] == "ok" and first["sources"][0]["content"] == body
    assert first["rejected"] and persist.await_count == 1
    assert second["reason"] == "no_new_public_urls" and calls.await_count == 2


@pytest.mark.asyncio
async def test_timeout_never_becomes_no_evidence_or_retries():
    retriever = WebRetriever(project_id="project", owner_id="owner", constraints={"allow_web_search": True})
    with (patch("services.web_retrieval.get_settings", return_value=SimpleNamespace(web_search_enabled=True, tavily_api_key="test")),
          patch.object(retriever, "_post", new=AsyncMock(side_effect=TimeoutError())) as post):
        result = await retriever.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
        repeated = await retriever.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
    assert result["status"] == "unavailable" and post.await_count == 1
    assert repeated["status"] == "unavailable"
    assert repeated["replay_reason"] == "prior_web_attempt_failed_no_automatic_replay"


@pytest.mark.asyncio
async def test_provider_io_requires_durable_quota_and_checks_owned_project():
    import uuid

    owner, project = str(uuid.uuid4()), str(uuid.uuid4())
    session = AsyncMock()
    session.get.return_value = SimpleNamespace(owner_id=owner)
    @asynccontextmanager
    async def factory():
        yield session
    sent = []
    def handler(request):
        assert session.commit.await_count == 1
        sent.append(request)
        return httpx.Response(200, json={"results": [], "usage": {"credits": 1}})
    retriever = WebRetriever(project_id=project, owner_id=owner, constraints={"allow_web_search": True},
                             transport=httpx.MockTransport(handler))
    with (patch("db.database.async_session_factory", factory),
          patch("services.quota.consume_quota", new=AsyncMock()) as quota):
        await retriever._post("search", {"query": "public term"})
        assert quota.await_count == 1 and len(sent) == 1
        session.get.return_value = SimpleNamespace(owner_id=str(uuid.uuid4()))
        with pytest.raises(PermissionError):
            await retriever._post("extract", {"urls": []})
    assert len(sent) == 1 and retriever.usage[0]["usage"] == {"credits": 1}


@pytest.mark.asyncio
async def test_llm_screen_budget_stop_is_not_retrieval_unavailable():
    from services.telemetry import LLMBudgetExceededError

    retriever = WebRetriever(project_id="project", owner_id="owner", constraints={"allow_web_search": True})
    with (patch("services.web_retrieval.get_settings", return_value=SimpleNamespace(web_search_enabled=True, tavily_api_key="test")),
          patch.object(retriever, "_post", new=AsyncMock(side_effect=LLMBudgetExceededError("limit"))) as post):
        result = await retriever.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
        repeated = await retriever.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
    assert result["status"] == "budget_exceeded"
    assert repeated["status"] == "budget_exceeded" and post.await_count == 1


@pytest.mark.asyncio
async def test_uncertain_http_usage_keeps_one_durable_reservation_across_gap_rounds():
    import uuid

    owner, project = str(uuid.uuid4()), str(uuid.uuid4())
    session = AsyncMock()
    session.get.return_value = SimpleNamespace(owner_id=owner)

    @asynccontextmanager
    async def factory():
        yield session

    sent = []

    def timeout(request):
        sent.append(request)
        raise httpx.ReadTimeout("synthetic timeout", request=request)

    retriever = WebRetriever(project_id=project, owner_id=owner, constraints={"allow_web_search": True},
                             transport=httpx.MockTransport(timeout))
    with (patch("services.web_retrieval.get_settings", return_value=SimpleNamespace(web_search_enabled=True, tavily_api_key="test")),
          patch("db.database.async_session_factory", factory),
          patch("services.web_retrieval.cached_snapshots", new=AsyncMock(return_value=[])),
          patch("services.quota.consume_quota", new=AsyncMock(return_value=True)) as quota):
        first = await retriever.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
        second = await retriever.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
    assert first["status"] == second["status"] == "unavailable"
    assert len(sent) == quota.await_count == session.commit.await_count == 1
    assert len(second["usage"]) == 1 and second["usage"][0]["status"] == "unknown"
    assert second["usage"][0]["reserved_credits"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("chunk_count", [1, 47])
async def test_existing_snapshot_covers_gap_without_new_provider_request(chunk_count):
    rows = snapshot_sources({"url": "https://example.edu/algorithm", "raw_content": "Supported algorithm facts. " * 10},
                            "2026-12-07T00:00:00Z")
    rows = [{**rows[0], "chunk_id": str(i)} for i in range(chunk_count)]
    async def rank(query, batch):
        assert len(batch) <= 40
        return batch, {}
    retriever = WebRetriever(project_id="project", owner_id="owner", constraints={"allow_web_search": True})
    with (patch("services.web_retrieval.get_settings", return_value=SimpleNamespace(
            web_search_enabled=True, tavily_api_key="test", retrieval_context_max_chars=6000)),
          patch("services.web_retrieval.cached_snapshots", new=AsyncMock(return_value=rows)),
          patch("services.local_reranker.rerank_candidates", new=AsyncMock(side_effect=rank)),
          patch("services.gap_retrieval.assess_evidence", new=AsyncMock(return_value={
              "missing_component_ids": [], "conflicting_component_ids": []})),
          patch.object(retriever, "_post", new=AsyncMock(side_effect=AssertionError("new provider I/O"))) as post):
        result = await retriever.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
    assert result["snapshot_cache_hit"] and result["sources"] == rows[:6000 // len(rows[0]["content"]) ]
    assert result["search_requests"] == result["extract_requests"] == post.await_count == 0


@pytest.mark.asyncio
async def test_snapshot_lookup_is_scoped_to_both_project_and_owner():
    import uuid

    from services.web_retrieval import cached_snapshots

    owner, project = uuid.uuid4(), uuid.uuid4()
    session = AsyncMock()
    session.scalars.return_value = SimpleNamespace(all=lambda: [])
    @asynccontextmanager
    async def factory():
        yield session
    with patch("db.database.async_session_factory", factory):
        assert await cached_snapshots(str(project), str(owner)) == []
    statement = session.scalars.await_args.args[0]
    assert "projects.owner_id" in str(statement) and "projects.id" in str(statement)
    assert str(owner) in statement.compile().params.values() and project in statement.compile().params.values()


@pytest.fixture(autouse=True)
def generated_query(monkeypatch):
    async def generate(payload, ids, **kwargs):
        return [{"query": "bubble sort time complexity", "component_ids": ids}]
    monkeypatch.setattr("services.web_query_generation.generate_queries", generate)


@pytest.mark.asyncio
@pytest.mark.parametrize("body_returned", [True, False])
async def test_empty_web_evidence_distinguishes_extraction_from_source_screen(body_returned):
    retriever = WebRetriever(project_id="project", owner_id="owner", constraints={"allow_web_search": True})
    async def post(operation, body):
        if operation == "search":
            return {"results": [{"url": "https://example.edu/course"}]}
        return {"results": [{"url": "https://example.edu/course", "raw_content": "Course content. " * 20}] if body_returned else [],
                "failed_results": [] if body_returned else [{"error": "provider extraction failed"}]}
    with (patch("services.web_retrieval.get_settings", return_value=SimpleNamespace(web_search_enabled=True, tavily_api_key="test")),
          patch.object(retriever, "_post", AsyncMock(side_effect=post)),
          patch("services.web_retrieval.public_url", AsyncMock(side_effect=lambda value: value)),
          patch("services.web_retrieval.screen_pages", AsyncMock(return_value=[]))):
        result = await retriever.retrieve(plan(), ["g1"], component_ids=["g1.c1"])
    assert result["status"] == "no_evidence" and result["sources"] == []
    assert result["reason"] == ("all_pages_rejected_by_source_screen" if body_returned else "no_usable_extracted_body")
    assert result["extraction"]["source_screen_rejected_pages"] == int(body_returned)
    assert result["extraction"]["failed_pages"] == int(not body_returned)
