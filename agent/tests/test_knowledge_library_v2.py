"""Regression tests for the gated v2 knowledge path."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.knowledge_library import (
    _diversify_teacher_pages,
    _material_cross_language_terms,
    _vector_literal,
    search_library,
    split_text,
)
from services.knowledge_service import _lexical_search_terms, stable_source_key
from services.retrieval import retrieve_knowledge_context


def test_split_text_preserves_long_material_without_truncation():
    content = "x" * 150_000
    chunks = split_text(content)
    assert len(chunks) > 100
    assert chunks[-1]["locator"].endswith("150000")
    assert chunks[0]["content"].startswith("x")


def test_near_duplicate_animation_pages_do_not_crowd_out_pseudocode():
    repeated = "堆插入过程：比较父节点并上滤。" * 20
    rows = [
        {"chunk_id": "p7", "source_key": "heap", "content": repeated},
        {"chunk_id": "p8", "source_key": "heap", "content": repeated + "新元素继续移动。"},
        {"chunk_id": "p13", "source_key": "heap", "content": "HeapInsert 伪代码和复杂度 O(log n)。" * 12},
    ]
    assert [row["chunk_id"] for row in _diversify_teacher_pages(rows, 2)] == ["p7", "p13"]
    # When no alternative exists, retaining a repeated page is preferable to
    # silently claiming that the knowledge base contains more distinct facts.
    assert len(_diversify_teacher_pages(rows[:2], 2)) == 2


def test_embedding_dimension_is_fixed_to_index_schema():
    with pytest.raises(ValueError, match="1024"):
        _vector_literal([0.1] * 1536)


def test_legacy_seed_has_22_distinct_stable_ids():
    seed_path = Path(__file__).resolve().parents[1] / "data" / "seed_knowledge.json"
    entries = json.loads(seed_path.read_text(encoding="utf-8"))
    keys = [stable_source_key(row["concept"], row.get("subject")) for row in entries]
    assert len(keys) == 22
    assert len(set(keys)) == 22
    assert "algo-dijkstra-constraints" in keys


def test_unknown_ascii_identifier_is_not_fragmented_into_false_positive_ngrams():
    assert _lexical_search_terms("zzzxqv_missing_topic_928341") == ["zzzxqv_missing_topic_928341"]
    assert "二分查找" in _lexical_search_terms("请解释二分查找")


def test_rod_cutting_aliases_are_specific_to_the_asked_concept_and_claims():
    query = "钢条切割问题的优化目标，以及长度 n 的钢条有多少种切法"
    assert _material_cross_language_terms(query) == [
        "rod-cutting", "maximum revenue", "ways to cut",
    ]
    assert _material_cross_language_terms("量子纠错表面码阈值") == []


def test_material_aliases_cover_common_bilingual_runtime_and_early_stop_phrases():
    assert _material_cross_language_terms("冒泡排序某一轮没有交换可以提前结束") == [
        "bubble sort", "bubblesort", "never swap", "no swap",
    ]
    assert _material_cross_language_terms("BFS 的运行时间和负环检测") == [
        "runtime", "negative cycle",
    ]
    assert _material_cross_language_terms("BFS 的 FIFO 队列") == ["queue"]
    assert _material_cross_language_terms("比较邻接矩阵与邻接表") == [
        "adjacency matrix", "adjacency list",
    ]


@pytest.mark.asyncio
async def test_bubble_topic_and_early_stop_are_both_lexical_candidates():
    session = AsyncMock()
    result = MagicMock()
    result.mappings.return_value.all.return_value = []
    session.execute.return_value = result
    with patch("services.knowledge_library._canonical_credential_available", return_value=False):
        await search_library(
            session, "冒泡排序相邻比较与交换，以及某一轮没有交换为何提前结束",
            owner_id=uuid.uuid4(), project_id=uuid.uuid4(), scope_filter="teacher",
        )
    statement, params = session.execute.await_args.args
    assert [params[f"term_{i}"] for i in range(4)] == [
        "%bubble sort%", "%bubblesort%", "%never swap%", "%no swap%",
    ]
    # Stable tie ordering keeps zero-score English pages reproducible without
    # privileging any particular gold page or bypassing document permissions.
    assert "score DESC, c.ordinal, c.id" in str(statement)
    assert "ORDER BY (CASE WHEN c.content ILIKE" in str(statement)


@pytest.mark.asyncio
async def test_empty_query_never_returns_arbitrary_seed():
    session = AsyncMock()
    assert await search_library(session, "   ") == []
    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_teacher_scope_is_enforced_in_database_query():
    session = AsyncMock()
    result = MagicMock()
    result.mappings.return_value.all.return_value = []
    session.execute.return_value = result
    owner_id, project_id = uuid.uuid4(), uuid.uuid4()
    with patch("services.knowledge_library._canonical_credential_available", return_value=False):
        rows = await search_library(session, "二分查找", owner_id=owner_id, project_id=project_id)
    assert rows == []
    statement, params = session.execute.await_args.args
    sql = str(statement)
    assert "s.owner_id = :owner_id" in sql
    assert "pks.project_id = :project_id" in sql
    assert "p.owner_id = :owner_text" in sql
    assert params["owner_id"] == owner_id
    assert params["owner_text"] == str(owner_id)
    assert params["project_id"] == project_id


@pytest.mark.asyncio
async def test_project_search_requires_owner():
    with pytest.raises(PermissionError):
        await search_library(AsyncMock(), "排序", project_id=uuid.uuid4())


@pytest.mark.asyncio
async def test_selected_materials_scope_rejects_unscoped_search_and_filters_sql():
    with pytest.raises(PermissionError):
        await search_library(AsyncMock(), "排序", scope_filter="teacher")
    session = AsyncMock()
    result = MagicMock()
    result.mappings.return_value.all.return_value = []
    session.execute.return_value = result
    with patch("services.knowledge_library._canonical_credential_available", return_value=False):
        await search_library(
            session, "排序", owner_id=uuid.uuid4(), project_id=uuid.uuid4(),
            scope_filter="teacher", material_filename="Sort.R",
        )
    sql = str(session.execute.await_args.args[0])
    assert "s.scope = 'teacher'" in sql
    assert "lower(s.title) = :material_filename" in sql
    assert "pks.project_id = :project_id" in sql
    assert session.execute.await_args.args[1]["material_filename"] == "sort.r"
    assert "c.content ILIKE :term_0" in sql
    assert "s.title NOT ILIKE" not in sql  # A real body hit remains valid when title shares the word.
    assert "OR s.title ILIKE :term_0" not in sql
    assert "similarity(s.title, :query)" not in sql


def test_requested_material_filename_uses_exact_unambiguous_filename():
    from services.knowledge_library import requested_material_filename

    assert requested_material_filename("仅依据 r/sorting/Sort.R，解释代码。") == "sort.r"
    assert requested_material_filename("对比 Sort.R 与 Sort.py") is None
    assert requested_material_filename("解释 queue.push 和 graph.vertex") is None


@pytest.mark.asyncio
async def test_english_material_aliases_are_lexical_but_remain_owner_project_scoped():
    session = AsyncMock()
    result = MagicMock()
    result.mappings.return_value.all.return_value = []
    session.execute.return_value = result
    owner_id, project_id = uuid.uuid4(), uuid.uuid4()
    with patch("services.knowledge_library._canonical_credential_available", return_value=False):
        await search_library(
            session, "钢条切割的优化目标和切法", owner_id=owner_id,
            project_id=project_id, scope_filter="teacher",
        )
    statement, params = session.execute.await_args.args
    sql = str(statement)
    assert params["term_0"] == "%rod-cutting%"
    assert params["term_1"] == "%maximum revenue%"
    assert params["term_2"] == "%ways to cut%"
    assert "s.scope = 'teacher'" in sql
    assert "s.owner_id = :owner_id" in sql
    assert "pks.project_id = :project_id" in sql
    assert params["owner_id"] == owner_id
    assert params["project_id"] == project_id


@pytest.mark.asyncio
async def test_material_bilingual_anchors_are_ranked_before_pool_limit():
    session = AsyncMock()
    result = MagicMock()
    result.mappings.return_value.all.return_value = []
    session.execute.return_value = result
    with patch("services.knowledge_library._canonical_credential_available", return_value=False):
        await search_library(session, "二叉搜索树最坏查找时间", owner_id=uuid.uuid4(),
                             project_id=uuid.uuid4(), scope_filter="teacher")
    sql, params = session.execute.await_args.args
    assert "binary search tree" in params["term_0"]
    assert "complexity" in params.values() or "%complexity%" in params.values()
    assert "ORDER BY (CASE WHEN c.content ILIKE" in str(sql)
    assert "LIMIT :limit" in str(sql)
    assert "pks.project_id = :project_id" in str(sql)


@pytest.mark.asyncio
async def test_rod_cutting_definition_page_beats_repeated_title_pages_without_embedding():
    def row(page: int, body: str) -> dict:
        return {
            "chunk_id": uuid.uuid4(), "source_key": "rod-lecture",
            "title": "19.动态规划.pdf", "scope": "teacher", "content": body,
            "source_url": None, "source_type": "upload", "author": None,
            "license": None, "metadata": {}, "subject": None, "difficulty": None,
            "version": "v1", "ordinal": page, "section": f"第 {page} 页",
            "locator": f"page:{page}", "score": 0.1,
        }

    lexical_rows = [
        row(page, f"The Rod-Cutting Problem: unrelated algorithm step {page}.")
        for page in range(4, 12)
    ] + [row(3, "The Rod-Cutting Problem. How to cut the rod to gain maximum revenue? "
               "There are ways to cut up a length rod.")]
    session = AsyncMock()
    result = MagicMock()
    result.mappings.return_value.all.return_value = lexical_rows
    session.execute.return_value = result
    with patch("services.knowledge_library._canonical_credential_available", return_value=False):
        hits = await search_library(
            session, "钢条切割的优化目标和多少种切法", top_k=5,
            owner_id=uuid.uuid4(), project_id=uuid.uuid4(), scope_filter="teacher",
        )
    assert hits[0]["locator"] == "page:3"


@pytest.mark.asyncio
async def test_selected_materials_forces_v2_even_when_general_flag_is_off():
    context = AsyncMock()
    context.__aenter__.return_value = AsyncMock()
    settings = type("Settings", (), {
        "knowledge_v2_enabled": False, "knowledge_search_top_k": 5,
        "retrieval_context_max_chars": 2000,
    })()
    search = AsyncMock(return_value=[])
    with (
        patch("db.database.async_session_factory", return_value=context),
        patch("services.knowledge_library.search_library", search),
        patch("services.knowledge_service.search_knowledge_pgvector", new_callable=AsyncMock) as legacy,
        patch("services.retrieval.get_settings", return_value=settings),
    ):
        result = await retrieve_knowledge_context(
            "排序", owner_id=str(uuid.uuid4()), project_id=str(uuid.uuid4()),
            selected_materials_only=True,
        )
    assert result["status"] == "no_evidence"
    assert result["evidence_policy"] == "selected_materials_only"
    assert search.await_args.kwargs["scope_filter"] == "teacher"
    legacy.assert_not_awaited()


@pytest.mark.asyncio
async def test_v2_retrieval_preserves_stable_source_and_precise_locator():
    context = AsyncMock()
    context.__aenter__.return_value = AsyncMock()
    search = AsyncMock(return_value=[{
        "id": "chunk-1", "chunk_id": "chunk-1", "source_key": "algo_binary_search",
        "concept": "二分查找", "content": "有序数组", "similarity": 0.91,
        "version": "2026.1", "section": "查找", "locator": "section:2",
        "scope": "builtin", "source_url": "https://example.org/search",
    }])
    settings = type("Settings", (), {
        "knowledge_v2_enabled": True, "knowledge_search_top_k": 5,
        "retrieval_context_max_chars": 2000,
    })()
    with (
        patch("db.database.async_session_factory", return_value=context),
        patch("services.knowledge_library.search_library", search),
        patch("services.retrieval.get_settings", return_value=settings),
    ):
        result = await retrieve_knowledge_context("二分查找")
    source = result["sources"][0]
    assert source["source_id"] == "algo_binary_search"
    assert source["chunk_id"] == "chunk-1"
    assert source["version"] == "2026.1"
    assert source["locator"] == "section:2"


@pytest.mark.asyncio
async def test_teacher_document_retains_multiple_page_citations():
    context = AsyncMock()
    context.__aenter__.return_value = AsyncMock()
    search = AsyncMock(return_value=[
        {
            "chunk_id": "page-2", "source_key": "teacher-material",
            "title": "lecture.pdf", "content": "binary search", "locator": "page:2",
            "version": "sha256:abc", "scope": "teacher", "similarity": 0.8,
        },
        {
            "chunk_id": "page-9", "source_key": "teacher-material",
            "title": "lecture.pdf", "content": "binary tree", "locator": "page:9",
            "version": "sha256:abc", "scope": "teacher", "similarity": 0.7,
        },
    ])
    settings = type("Settings", (), {
        "knowledge_v2_enabled": True, "knowledge_search_top_k": 5,
        "retrieval_context_max_chars": 2000,
    })()
    with (
        patch("db.database.async_session_factory", return_value=context),
        patch("services.knowledge_library.search_library", search),
        patch("services.retrieval.get_settings", return_value=settings),
    ):
        result = await retrieve_knowledge_context("binary")
    assert [(item["title"], item["source_id"], item["locator"])
            for item in result["sources"]] == [
        ("lecture.pdf", "teacher-material", "page:2"),
        ("lecture.pdf", "teacher-material", "page:9"),
    ]
