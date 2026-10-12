"""Actual local ranking + scoped PG retrieval; synthetic evidence, no paid calls."""

import os
import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from services.agentic_retrieval import retrieve_agentic_context
from services.knowledge_library import index_source
from services.query_plan import build_query_plan
from services.structured_material import chunks_from_structure, from_text
from services.teacher_library import teacher_source_key

pytestmark = pytest.mark.skipif(
    not os.getenv("EDUFLOW_TEST_DATABASE_URL") or os.getenv("EDUFLOW_TEST_DB_DISPOSABLE") != "1"
    or os.getenv("EDUFLOW_TEST_LOCAL_RERANKER") != "1",
    reason="disposable database and explicit local-reranker execution required",
)


@pytest.mark.asyncio
async def test_actual_goal_retrieval_rank_restore_and_owner_project_scope():
    engine = create_async_engine(os.environ["EDUFLOW_TEST_DATABASE_URL"])
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner, other, project, unlinked, foreign, material = [uuid.uuid4() for _ in range(6)]
    raw = (
        "Breadth-first search\n====================\n\nQueue\n-----\n\n"
        "Breadth-first search uses a first-in first-out queue. It processes vertices in discovery order, layer by layer.\n\n"
        "Each vertex is marked discovered before enqueueing, so duplicate queue entries are avoided.\n\n"
        "Runtime\n-------\n\nWith an adjacency list, breadth-first search visits vertices and scans all adjacency lists. "
        "The running time is O(V+E), and auxiliary queue and visited storage take O(V) space.\n\n"
        "Author\n------\n\n.. avmetadata::\n   :author: Test Metadata\n"
    )
    chunks = chunks_from_structure(from_text(raw, format="rst"))["chunks"]
    topic = "按课件说明BFS队列机制与邻接表运行时间"
    goals = [{"description": "BFS uses a FIFO queue to visit vertices layer by layer", "kind": "material",
              "requirements": ["FIFO queue preserves discovery order"], "premises": [],
              "queries": ["breadth-first search first-in first-out queue", "breadth-first search discovery order"]},
             {"description": "BFS running time with an adjacency list", "kind": "material",
              "requirements": ["running time O(V+E)"], "premises": ["adjacency list representation"],
              "queries": ["breadth-first search adjacency list runtime", "breadth-first search running time storage"]}]
    plan = build_query_plan(goals, topic)
    try:
        async with sessions() as session:
            for uid in (owner, other):
                await session.execute(text("INSERT INTO users(id,email,nickname,password_hash,role) VALUES (:id,:email,'goal fixture','disabled','teacher')"),
                                      {"id": uid, "email": f"{uid}@isolated.invalid"})
            for pid, uid in ((project, owner), (unlinked, owner), (foreign, other)):
                await session.execute(text("INSERT INTO projects(id,title,owner_id) VALUES (:id,'goal retrieval',:owner)"),
                                      {"id": pid, "owner": str(uid)})
            await session.execute(text("""INSERT INTO materials(id,owner_id,original_filename,stored_filename,media_type,size_bytes,status,is_library)
                VALUES (:id,:owner,'bfs.md','bfs.md','text/markdown',100,'parsed',true)"""), {"id": material, "owner": owner})
            result = await index_source(session, source_key=teacher_source_key(material), scope="teacher",
                title="synthetic BFS", version="goal-fixture-v3", chunks=chunks, owner_id=owner,
                material_id=material, publish=True, allow_embedding=False)
            await session.execute(text("INSERT INTO project_knowledge_sources(project_id,source_id) VALUES (:project,:source)"),
                                  {"project": project, "source": uuid.UUID(result["source_id"])})
            await session.commit()
        with (
            patch("db.database.async_session_factory", sessions),
            patch("services.knowledge_library._canonical_credential_available", return_value=False),
            patch("services.knowledge_library.generate_embedding", side_effect=AssertionError("paid call")),
        ):
            found = await retrieve_agentic_context(topic, plan, project_id=str(project), owner_id=str(owner))
            assert found["status"] == "ok"
            assert found["semantic_coverage_verified"] is False
            assert found["trace"]["ranking_unit"] == "per_goal_top5"
            assert len(found["trace"]["goal_traces"]) == 2
            assert all(goal["reranker"]["status"] == "ok" for goal in found["trace"]["goal_traces"])
            assert all(goal["reranker"]["passage_truncated"] is False for goal in found["trace"]["goal_traces"])
            assert any("first-in first-out" in row["content"] for row in found["sources"])
            assert any("O(V+E)" in row["content"] for row in found["sources"])
            assert not any("avmetadata" in row["content"] for row in found["sources"])
            for row in found["sources"]:
                start, end = map(int, row["locator"].split("char:")[1].split("-"))
                assert row["content"] == raw[start:end]
            for pid, uid in ((unlinked, owner), (foreign, other), (project, other)):
                denied = await retrieve_agentic_context(topic, plan, project_id=str(pid), owner_id=str(uid))
                assert denied["status"] == "no_evidence" and not denied["sources"]
    finally:
        async with sessions() as session:
            for uid in (owner, other):
                await session.execute(text("DELETE FROM users WHERE id=:id"), {"id": uid})
            await session.commit()
        await engine.dispose()
