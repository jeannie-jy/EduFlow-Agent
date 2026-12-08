"""Unified routing against a disposable PostgreSQL; no provider model calls."""

import asyncio
import os
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from services.evidence_retrieval import EvidenceRetrievalSession
from services.evidence_workflow import resolve_project_owner
from services.knowledge_library import index_source
from services.query_plan import build_query_plan
from services.tool_runtime import ToolExecutionContext

TEST_URL = os.getenv("EDUFLOW_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_URL or os.getenv("EDUFLOW_TEST_DB_DISPOSABLE") != "1",
    reason="explicit disposable PostgreSQL required",
)


@pytest.mark.asyncio
async def test_unified_real_library_scope_routing_and_ownership():
    engine = create_async_engine(TEST_URL)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner, other, project, unlinked, foreign, material = [uuid.uuid4() for _ in range(6)]
    topic = "Dijkstra heapq"
    body = "Dijkstra uses heapq as a priority queue. All edge weights must be nonnegative. " * 3

    def make_plan(components):
        return build_query_plan([{"description": topic, "kind": "material",
            "requirements": ["Dijkstra heapq priority queue", "nonnegative edge weights"][:components],
            "premises": [], "queries": [topic]}], topic)

    def request(pid, actor, components=1):
        return EvidenceRetrievalSession(topic=topic, plan=make_plan(components),
            project_id=str(pid), owner_id=str(actor),
            constraints={"knowledge_scope": "selected_materials"})

    async def rank(_query, rows):
        return rows, {"device": "mock", "synthetic_only": True}

    try:
        async with sessions() as db:
            for uid in (owner, other):
                await db.execute(text("INSERT INTO users(id,email,nickname,password_hash,role) "
                    "VALUES (:id,:email,'unified fixture','disabled','teacher')"),
                    {"id": uid, "email": f"{uid}@isolated.invalid"})
            for pid, uid in ((project, owner), (unlinked, owner), (foreign, other)):
                await db.execute(text("INSERT INTO projects(id,title,owner_id) VALUES (:id,'unified test',:owner)"),
                                 {"id": pid, "owner": str(uid)})
            await db.execute(text("INSERT INTO materials(id,owner_id,original_filename,stored_filename,media_type,size_bytes,status,is_library) "
                "VALUES (:id,:owner,'dijkstra.md','dijkstra.md','text/markdown',256,'parsed',true)"),
                {"id": material, "owner": owner})
            indexed = await index_source(db, source_key=f"teacher:{material}", scope="teacher",
                title=topic, version="unified-acceptance-v1", owner_id=owner, material_id=material,
                chunks=[{"section": "Dijkstra", "locator": f"page:1;char:0-{len(body)}", "content": body}],
                allow_embedding=False, publish=True)
            await db.execute(text("INSERT INTO project_knowledge_sources(project_id,source_id) VALUES (:pid,:sid)"),
                             {"pid": project, "sid": uuid.UUID(indexed["source_id"])})
            await db.commit()
        with (
            patch("db.database.async_session_factory", sessions),
            patch("services.knowledge_library._canonical_credential_available", return_value=False),
            patch("services.gap_retrieval.assess_evidence", AsyncMock(return_value={
                "missing_component_ids": [], "conflicting_component_ids": []})),
            patch("services.local_reranker.rerank_candidates", AsyncMock(side_effect=rank)),
        ):
            basic = await request(project, owner).retrieve(topic)
            assert basic["status"] == "ok" and basic["strategy"] == "basic"
            assert basic["sources"][0]["content"] == body
            assert basic["sources"][0]["version"] == "unified-acceptance-v1"
            assert basic["trace"]["case_ranking_protocol"] == "case_round_robin_top5_before_expansion_v1"
            assert basic["trace"]["case_ranked_chunks"][0]["content"] == body
            enhanced = await request(project, owner, components=2).retrieve(topic)
            assert enhanced["status"] == "ok" and enhanced["strategy"] == "agentic"
            assert enhanced["sources"][0]["chunk_id"] == basic["sources"][0]["chunk_id"]
            assert enhanced["trace"]["case_ranked_chunks"][0]["chunk_id"] == basic["sources"][0]["chunk_id"]
            # Real PG retrieval must also obey the request-wide cache and upgrade
            # lifecycle. Only evidence assessment/ranking are controlled here.
            cached = request(project, owner)
            with patch.object(cached, "_basic", AsyncMock(wraps=cached._basic)) as backend:
                left, right = await asyncio.gather(cached.retrieve(topic), cached.retrieve(topic))
                assert left["sources"] == right["sources"] and left["sources"]
                assert backend.await_count == 1 and cached.calls == 1

            upgraded = request(project, owner)
            with patch("services.gap_retrieval.assess_evidence", AsyncMock(return_value={
                    "missing_component_ids": ["g1.c1"], "conflicting_component_ids": []})), patch.object(
                    upgraded, "_basic", AsyncMock(wraps=upgraded._basic)) as basic_backend:
                first = await upgraded.retrieve(topic)
                assert first["sources"] and first["strategy"] == "agentic" and upgraded.upgraded
                await upgraded.retrieve(topic + " priority queue")
                assert basic_backend.await_count == 1
                stopped = await upgraded.repair(upgraded.plan, ["g1"])
                assert stopped["stop_reason"] == "retrieval_limit" and not stopped["sources"]
                assert upgraded.repair_count == 0

            direct = request(project, owner, components=2)
            assert (await direct.retrieve(topic))["sources"]
            for _ in range(2):
                assert (await direct.repair(direct.plan, ["g1"]))["sources"]
            exhausted = await direct.repair(direct.plan, ["g1"])
            assert exhausted["stop_reason"] == "retrieval_limit" and not exhausted["sources"]
            assert direct.repair_count == 2 and not direct.upgraded

            for pid, actor in ((unlinked, owner), (foreign, other), (project, other)):
                result = await request(pid, actor).retrieve(topic)
                assert result["status"] == "no_evidence", result
                assert not result["sources"]
            with pytest.raises(PermissionError):
                await resolve_project_owner(ToolExecutionContext.from_project_id(str(project), actor_id=str(other)))
            assert await resolve_project_owner(ToolExecutionContext.from_project_id(
                str(project), actor_id=str(other), actor_role="admin")) == str(owner)
    finally:
        async with sessions() as db:
            await db.execute(text("DELETE FROM projects WHERE id IN (:a,:b,:c)"),
                             {"a": project, "b": unlinked, "c": foreign})
            await db.execute(text("DELETE FROM users WHERE id IN (:a,:b)"), {"a": owner, "b": other})
            await db.commit()
        await engine.dispose()
