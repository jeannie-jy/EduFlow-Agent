from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.knowledge_library import search_library
from services.retrieval_diagnostics import SearchResults


@pytest.mark.asyncio
async def test_library_keeps_full_tail_and_records_embedding_failure():
    row = {"chunk_id": "c1", "source_key": "lecture", "title": "lecture", "scope": "builtin",
           "content": "x" * 1050 + " condition at the tail", "subject": None, "difficulty": 1,
           "version": "v1", "section": "", "locator": "page:1", "source_url": None,
           "author": None, "license": None, "source_type": "pdf", "metadata": {}, "score": .8}
    result = MagicMock()
    result.mappings.return_value.all.return_value = [row]
    session = AsyncMock()
    session.execute.return_value = result
    with (patch("services.knowledge_library._canonical_credential_available", return_value=True),
          patch("services.knowledge_library.generate_embedding", AsyncMock(side_effect=RuntimeError("provider failed")))):
        rows = await search_library(session, "lecture")
    assert rows[0]["content"].endswith("condition at the tail")
    assert rows.diagnostics["successful_channels"] == ["keyword"]
    assert rows.diagnostics["degradation_reason"] == "semantic_search_failed:RuntimeError"


@pytest.mark.asyncio
async def test_outer_context_reports_keyword_even_with_configured_embedding():
    from services.retrieval import retrieve_knowledge_context

    rows = SearchResults([{"source_key": "s1", "chunk_id": "c1", "content": "facts", "locator": "page:1"}],
                         channels=["keyword"], degradation_reason="embedding_failed:RuntimeError")
    with (patch("db.database.async_session_factory", return_value=AsyncMock()),
          patch("services.knowledge_service.search_knowledge_pgvector", AsyncMock(return_value=rows)),
          patch("services.provider_credentials.current_embedding_credential", return_value=object()),
          patch("services.retrieval.get_settings", return_value=SimpleNamespace(
              knowledge_v2_enabled=False, knowledge_search_top_k=5, retrieval_context_max_chars=2000))):
        context = await retrieve_knowledge_context("topic")
    assert context["mode"] == "keyword"
    assert context["degradation_reasons"] == ["embedding_failed:RuntimeError"]


@pytest.mark.asyncio
async def test_empty_successful_semantic_query_keeps_full_candidate_pool_in_trace():
    row = {"chunk_id": "c1", "source_key": "lecture", "title": "lecture", "scope": "builtin",
           "content": "first complete fact", "subject": None, "difficulty": 1,
           "version": "v1", "section": "", "locator": "page:1", "source_url": None,
           "author": None, "license": None, "source_type": "pdf", "metadata": {}, "score": .8}
    lexical, semantic = MagicMock(), MagicMock()
    lexical.mappings.return_value.all.return_value = [row, {**row, "chunk_id": "c2", "locator": "page:2"}]
    semantic.mappings.return_value.all.return_value = []
    session = AsyncMock()
    session.execute.side_effect = [lexical, semantic]
    session.begin_nested = MagicMock(return_value=AsyncMock())
    with (patch("services.knowledge_library._canonical_credential_available", return_value=True),
          patch("services.knowledge_library.generate_embedding", AsyncMock(return_value=[])),
          patch("services.knowledge_library._vector_literal", return_value="[]")):
        rows = await search_library(session, "lecture", top_k=1)
    assert len(rows) == 1
    assert rows.diagnostics["channel_candidate_counts"] == {"keyword": 2, "semantic": 0}
    assert len(rows.diagnostics["candidate_chunks"]) == 2
    assert rows.diagnostics["contributing_channels"] == ["keyword"]


@pytest.mark.asyncio
async def test_context_mode_reports_actual_candidate_channels_not_only_execution():
    from services.retrieval import retrieve_knowledge_context

    rows = SearchResults([{"source_key": "s1", "chunk_id": "c1", "content": "facts", "locator": "page:1",
                           "matched_by": ["keyword"]}], channels=["keyword", "semantic"],
                         candidate_counts={"keyword": 1, "semantic": 0})
    with (patch("db.database.async_session_factory", return_value=AsyncMock()),
          patch("services.knowledge_service.search_knowledge_pgvector", AsyncMock(return_value=rows)),
          patch("services.provider_credentials.current_embedding_credential", return_value=object()),
          patch("services.retrieval.get_settings", return_value=SimpleNamespace(
              knowledge_v2_enabled=False, knowledge_search_top_k=5, retrieval_context_max_chars=2000))):
        context = await retrieve_knowledge_context("topic")
    assert context["mode"] == "keyword"
    assert context["successful_channels"] == ["keyword", "semantic"]
    assert context["trace"]["selected_channel_counts"]["semantic"] == 0
