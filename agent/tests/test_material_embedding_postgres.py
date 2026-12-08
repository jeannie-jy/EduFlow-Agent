"""Disposable PostgreSQL vector publication/idempotency, with mocked embeddings only."""
import os
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from services.knowledge_library import index_source, search_library
from services.provider_credentials import credential_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("EDUFLOW_TEST_DATABASE_URL") or os.getenv("EDUFLOW_TEST_DB_DISPOSABLE") != "1",
    reason="explicit disposable PostgreSQL required",
)


@pytest.mark.asyncio
async def test_vector_publication_is_atomic_and_same_version_does_not_pay_twice():
    engine = create_async_engine(os.environ["EDUFLOW_TEST_DATABASE_URL"])
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    key = "embedding-test-" + uuid.uuid4().hex
    chunks = [{"section": "章一", "locator": "page:1", "content": "原创测试资料"}]
    args = dict(source_key=key, scope="builtin", title="测试", chunks=chunks,
                publish=True, review_status="approved")
    credential = SimpleNamespace(model="text-embedding-v4")
    embedding = AsyncMock(return_value=[0.01] * 1024)
    try:
        with credential_scope(None, credential), patch("services.knowledge_library.generate_embedding", embedding):
            async with sessions() as s:
                old = await index_source(s, version="v1", **args)
                await s.commit()
            async with sessions() as s:
                result = await index_source(s, version="v1:embedding-v4", allow_embedding=True, **args)
                await s.commit()
            async with sessions() as s:
                await index_source(s, version="v1:embedding-v4", allow_embedding=True, **args)
                await s.commit()
            assert embedding.await_count == 1
            async with sessions() as s:
                vectors = await s.scalar(text("SELECT count(*) FROM knowledge_chunks WHERE version_id=:id AND embedding IS NOT NULL"), {"id": uuid.UUID(result["version_id"])})
                assert vectors == 1
                hits = await search_library(s, "unmatchedsemanticquery")
                hit = next(row for row in hits if row["source_key"] == key)
                assert hit["matched_by"] == ["semantic"]
                assert hit["version"] == "v1:embedding-v4" and hit["locator"] == "page:1"
                hybrid = await search_library(s, "原创测试资料")
                hit = next(row for row in hybrid if row["source_key"] == key)
                assert set(hit["matched_by"]) == {"keyword", "semantic"}
                embedding.side_effect = RuntimeError("synthetic provider outage")
                with pytest.raises(RuntimeError):
                    await index_source(s, version="v2:embedding-v4", allow_embedding=True, **args)
                await s.rollback()
                current = await s.scalar(text("SELECT id FROM knowledge_versions WHERE source_id=:id AND is_current"), {"id": uuid.UUID(old["source_id"])})
                assert str(current) == result["version_id"]
    finally:
        async with sessions() as s:
            await s.execute(text("DELETE FROM knowledge_sources WHERE source_key=:key"), {"key": key})
            await s.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_wide_candidate_profile_retains_subthreshold_vectors_for_later_ranking():
    engine = create_async_engine(os.environ["EDUFLOW_TEST_DATABASE_URL"])
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    key = "wide-pool-" + uuid.uuid4().hex
    indexed = [0.0, 1.0] + [0.0] * 1022
    query = [1.0, 0.0] + [0.0] * 1022
    embedding = AsyncMock(return_value=indexed)
    try:
        with credential_scope(None, SimpleNamespace(model="text-embedding-v4")), patch(
            "services.knowledge_library.generate_embedding", embedding,
        ):
            async with sessions() as session:
                await index_source(session, source_key=key, scope="builtin", title="低相似候选夹具",
                    version="wide-fixture", chunks=[{"section": "定义", "locator": "section:1",
                        "content": "只用于检查候选过滤机制的合成正文。"}],
                    allow_embedding=True, publish=True, review_status="approved")
                await session.commit()
            embedding.return_value = query
            async with sessions() as session:
                legacy = await search_library(session, "unmatchedsemanticidentifierzzz")
                wide = await search_library(session, "unmatchedsemanticidentifierzzz", top_k=40,
                                            candidate_profile="agentic_v3")
                assert all(row["source_key"] != key for row in legacy)
                retained = next(row for row in wide if row["source_key"] == key)
                assert retained["similarity"] == pytest.approx(0.0)
                assert retained["matched_by"] == ["semantic"]
                assert wide.diagnostics["candidate_policy"]["semantic_threshold"] is None
                assert len(wide) <= 40
    finally:
        async with sessions() as session:
            await session.execute(text("DELETE FROM knowledge_sources WHERE source_key=:key"), {"key": key})
            await session.commit()
        await engine.dispose()
