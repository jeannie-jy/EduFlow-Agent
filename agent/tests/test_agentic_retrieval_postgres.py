"""Actual local ranking + scoped PG retrieval; synthetic evidence, no paid calls."""

import json
import os
import uuid
from unittest.mock import AsyncMock, patch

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
async def test_actual_goal_retrieval_rank_restore_and_owner_project_scope(monkeypatch):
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
                title="synthetic.r", version="goal-fixture-v3", chunks=chunks, owner_id=owner,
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
            from services.knowledge_library import search_library

            async with sessions() as session:
                scoped = {"owner_id": owner, "project_id": project, "scope_filter": "teacher"}
                assert await search_library(session, "breadth-first search", material_filename="synthetic.r", **scoped)
                assert not await search_library(session, "breadth-first search", material_filename="other.r", **scoped)
                assert not await search_library(session, "breadth-first search", material_filename="synthetic.r",
                                                **{**scoped, "project_id": foreign})
                bounded_source = await search_library(session, "totally-unmatched", top_k=40,
                                                      candidate_profile="agentic_v3",
                                                      material_filename="synthetic.r", **scoped)
                assert len(bounded_source) == len(chunks)
                assert "scoped_source" in bounded_source.diagnostics["contributing_channels"]
            for row in found["sources"]:
                start, end = map(int, row["locator"].split("char:")[1].split("-"))
                assert row["content"] == raw[start:end]
            # Real SQL/local ranking and main-node wiring, with synthetic model
            # fixtures. This checks the protocol, never semantic acceptance.
            from agents.nodes import knowledge_node

            async def model(**kwargs):
                assert kwargs["max_attempts"] == 1
                if "reviews" in kwargs["output_schema"]["properties"]:
                    payload = json.loads(kwargs["user_message"].split("\n", 1)[1])
                    return {"reviews": [{"fact_id": fact["fact_id"], "verdict": "supported",
                        **{key: "supported" for key in ("scope_verdict", "conditions_verdict", "conflict_verdict")}, "supported_component_ids": fact["component_ids"], "reason": "synthetic fixture"}
                        for fact in payload["facts"]]}
                payload, _ = json.JSONDecoder().raw_decode(kwargs["user_message"].rsplit("\n片段：", 1)[1])
                queue = next(item for item in payload if "first-in first-out" in item["quote_choices"][0]["quote"])
                runtime = next(item for item in payload if "O(V+E)" in item["quote_choices"][0]["quote"])
                facts = [{"statement": queue["quote_choices"][0]["quote"], "premises": [], "goal_ids": ["g1"],
                          "component_ids": ["g1.c1"], "evidence_refs": [{"tag": queue["tag"], "choice": 1}]},
                         {"statement": runtime["quote_choices"][0]["quote"], "premises": ["adjacency list"], "goal_ids": ["g2"],
                          "component_ids": ["g2.c1", "g2.p1"],
                          "evidence_refs": [{"tag": runtime["tag"], "choice": 1}]}]
                return {"concepts": [], "edges": [], "key_terms": [], "teaching_facts": facts,
                        "evidence_scope": kwargs["output_schema"]["properties"]["evidence_scope"]["enum"][0]}
            with patch("agents.nodes.call_llm_structured", new=AsyncMock(side_effect=model)) as mocked:
                state = await knowledge_node({"user_input": topic, "teaching_plan": {"query_plan": plan},
                    "constraints": {"knowledge_scope": "selected_materials"}, "actor_id": str(owner), "project_id": str(project)})
            assert mocked.await_count == 2
            assert state["teaching_evidence_pack"]["schema_version"] == "teaching_evidence_v2"
            assert not state["teaching_evidence_pack"]["missing_component_ids"]
            assert state["retrieval"]["fact_revision"]["repair_attempts"] == 0
            assert not state["teaching_evidence_pack"]["semantic_entailment_verified"]
            public_only = await retrieve_agentic_context(topic, plan, project_id=str(project), owner_id=str(owner),
                selected_materials_only=False, include_project_materials=False)
            assert public_only["status"] == "no_evidence" and not public_only["sources"]
            for pid, uid in ((unlinked, owner), (foreign, other), (project, other)):
                denied = await retrieve_agentic_context(topic, plan, project_id=str(pid), owner_id=str(uid))
                assert denied["status"] == "no_evidence" and not denied["sources"]
    finally:
        async with sessions() as session:
            for uid in (owner, other):
                await session.execute(text("DELETE FROM users WHERE id=:id"), {"id": uid})
            await session.commit()
        await engine.dispose()
