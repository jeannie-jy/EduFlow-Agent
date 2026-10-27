from unittest.mock import AsyncMock, patch

import pytest

from services.gap_retrieval import retrieve_gap_evidence


def row(key, scope="teacher"):
    return {"source_id": key, "chunk_id": key, "version": "v1", "scope": scope, "content": "正文证据。" * 20}


@pytest.mark.asyncio
async def test_local_sufficient_never_searches_web():
    local = AsyncMock(return_value={"status": "ok", "sources": [row("local")]})
    web = AsyncMock()
    with patch("services.gap_retrieval.assess_evidence", new=AsyncMock(return_value={"missing_component_ids": [], "conflicting_component_ids": []})):
        result = await retrieve_gap_evidence({}, ["g1"], ["g1.c1"], [], local=local, web=web, max_chars=6000)
    assert result["status"] == "ok" and web.retrieve.await_count == 0


@pytest.mark.asyncio
async def test_local_outage_is_not_a_reason_to_send_questions_to_web():
    web = AsyncMock()
    result = await retrieve_gap_evidence({}, [], [], [], local=AsyncMock(return_value={"status": "unavailable"}), web=web, max_chars=6000)
    assert result["status"] == "unavailable" and web.retrieve.await_count == 0


@pytest.mark.asyncio
async def test_web_only_after_gap_and_conflict_remains_explicit():
    web = AsyncMock()
    web.retrieve.return_value = {"status": "ok", "sources": [row("network", "web")]}
    with patch("services.gap_retrieval.assess_evidence", new=AsyncMock(side_effect=[
        {"missing_component_ids": ["g1.c1"], "conflicting_component_ids": []},
        {"missing_component_ids": [], "conflicting_component_ids": ["g1.c1"]}])):
        result = await retrieve_gap_evidence({"goals": []}, ["g1"], ["g1.c1"], [row("initial")],
            local=AsyncMock(return_value={"status": "ok", "sources": [row("local")]}), web=web, max_chars=600)
    assert result["conflicting_component_ids"] == ["g1.c1"]
    assert any(source["scope"] == "web" for source in result["sources"])
    assert sum(len(source["content"]) for source in result["sources"]) <= 600
