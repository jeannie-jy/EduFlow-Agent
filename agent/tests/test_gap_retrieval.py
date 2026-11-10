from unittest.mock import AsyncMock, patch

import pytest

from services.gap_retrieval import retrieve_gap_evidence


@pytest.mark.asyncio
async def test_only_unresolved_components_reach_web_and_failure_keeps_local_sources():
    local_row = row("local")
    web = AsyncMock()
    web.retrieve.return_value = {"status": "unavailable", "sources": [], "reason": "web_query_rejected"}
    with patch("services.gap_retrieval.assess_evidence", new=AsyncMock(return_value={
            "missing_component_ids": ["g1.c2"], "conflicting_component_ids": ["g1.c3"]})):
        result = await retrieve_gap_evidence({}, ["g1"], ["g1.c1", "g1.c2", "g1.c3"], [],
            local=AsyncMock(return_value={"status": "ok", "sources": [local_row]}), web=web, max_chars=6000)
    assert web.retrieve.await_args.kwargs["component_ids"] == ["g1.c2", "g1.c3"]
    assert result["status"] == "unavailable" and result["sources"] == [local_row]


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


@pytest.mark.asyncio
async def test_web_sampling_cannot_hide_a_larger_local_conflicting_passage():
    original = {**row("original"), "content": "A" * 400}
    extra = {**row("extra"), "content": "B" * 100}
    network = {**row("network", "web"), "content": "C" * 100}
    web = AsyncMock()
    web.retrieve.return_value = {"status": "ok", "sources": [network]}

    async def assess(_plan, sources, _missing):
        assert original in sources
        conflict = network in sources
        return {"missing_component_ids": [] if conflict else ["g1.c1"],
                "conflicting_component_ids": ["g1.c1"] if conflict else []}

    with patch("services.gap_retrieval.assess_evidence", new=AsyncMock(side_effect=assess)):
        result = await retrieve_gap_evidence({"goals": []}, ["g1"], ["g1.c1"], [original],
            local=AsyncMock(return_value={"status": "ok", "sources": [extra]}), web=web, max_chars=600)
    assert original not in result["sources"]  # display sample is smaller than assessment
    assert result["conflicting_component_ids"] == ["g1.c1"]
    assert result["gap_assessment_context"]["local_chunks_retained"] == 2
    assert result["gap_assessment_context"]["context_chars"] <= 1200
    assert sum(len(source["content"]) for source in result["sources"]) <= 600
