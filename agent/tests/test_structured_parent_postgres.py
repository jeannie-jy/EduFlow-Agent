"""Real scoped parent recovery in an explicitly disposable DB; no model calls."""

from __future__ import annotations

import os
import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from services.knowledge_library import (
    index_source,
    material_parent_context,
    publish_version,
    search_library,
)
from services.structured_material import chunks_from_structure, from_text
from services.teacher_library import teacher_source_key

TEST_URL = os.getenv("EDUFLOW_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_URL or os.getenv("EDUFLOW_TEST_DB_DISPOSABLE") != "1",
                                reason="explicit disposable PostgreSQL required")


@pytest.mark.asyncio
async def test_parent_scope_version_rollback_and_delete():
    engine = create_async_engine(TEST_URL)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner, other, project, unlinked, foreign, material = [uuid.uuid4() for _ in range(6)]
    source_key = teacher_source_key(material)
    raw = "# BFS\n\n" + "Queue traversal preserves visit order. " * 70 + "\n\nFIFO.\n\n# Other topic\n\nUNRELATED_SECRET.\n"
    chunks = chunks_from_structure(from_text(raw, format="md"))["chunks"]
    try:
        async with sessions() as session:
            for uid in (owner, other):
                await session.execute(text("INSERT INTO users(id,email,nickname,password_hash,role) VALUES (:id,:email,'fixture','disabled','teacher')"),
                                      {"id": uid, "email": f"{uid}@isolated.invalid"})
            for pid, uid in ((project, owner), (unlinked, owner), (foreign, other)):
                await session.execute(text("INSERT INTO projects(id,title,owner_id) VALUES (:id,'parent test',:owner)"),
                                      {"id": pid, "owner": str(uid)})
            await session.execute(text("""INSERT INTO materials(id,owner_id,original_filename,stored_filename,media_type,size_bytes,status,is_library)
                VALUES (:id,:owner,'course.md','course.md','text/markdown',100,'parsed',true)"""), {"id": material, "owner": owner})
            first = await index_source(session, source_key=source_key, scope="teacher", title="course", version="v3-a",
                                       chunks=chunks, owner_id=owner, material_id=material, publish=True)
            await session.execute(text("INSERT INTO project_knowledge_sources(project_id,source_id) VALUES (:project,:source)"),
                                  {"project": project, "source": uuid.UUID(first["source_id"])})
            await session.commit()
        async with sessions() as session:
            row = (await session.execute(text("""SELECT c.id AS chunk_id,c.parent_key,v.version,s.source_key
                FROM knowledge_chunks c JOIN knowledge_versions v ON v.id=c.version_id
                JOIN knowledge_sources s ON s.id=v.source_id WHERE s.source_key=:source AND c.ordinal=0"""),
                                        {"source": source_key})).mappings().one()
            anchor = dict(row)
            recovered = await material_parent_context(session, [anchor], project_id=str(project), owner_id=str(owner))
            assert recovered and all(r["parent_key"] == anchor["parent_key"] for r in recovered)
            assert not any("UNRELATED_SECRET" in r["content"] for r in recovered)
            for item in recovered:
                start, end = map(int, item["locator"].split("char:")[1].split("-"))
                assert raw[start:end] == item["content"]
            assert not await material_parent_context(session, [anchor], project_id=str(unlinked), owner_id=str(owner))
            assert not await material_parent_context(session, [anchor], project_id=str(foreign), owner_id=str(other))
            assert not await material_parent_context(session, [{**anchor, "parent_key": "f" * 64}], project_id=str(project), owner_id=str(owner))
            with patch("services.knowledge_library._canonical_credential_available", return_value=False):
                hits = await search_library(session, "FIFO", project_id=project, owner_id=owner, scope_filter="teacher")
            assert hits and hits[0]["content_kind"] == "paragraph"
            updated = chunks_from_structure(from_text(raw.replace("FIFO.", "FIFO queue."), format="md"))["chunks"]
            await index_source(session, source_key=source_key, scope="teacher", title="course", version="v3-b",
                               chunks=updated, owner_id=owner, material_id=material, publish=True)
            assert not await material_parent_context(session, [anchor], project_id=str(project), owner_id=str(owner))
            await publish_version(session, source_id=uuid.UUID(first["source_id"]), version_id=uuid.UUID(first["version_id"]))
            assert await material_parent_context(session, [anchor], project_id=str(project), owner_id=str(owner))
            await session.execute(text("DELETE FROM materials WHERE id=:id"), {"id": material})
            assert not await material_parent_context(session, [anchor], project_id=str(project), owner_id=str(owner))
            await session.commit()
    finally:
        async with sessions() as session:
            for uid in (owner, other):
                await session.execute(text("DELETE FROM users WHERE id=:id"), {"id": uid})
            await session.commit()
        await engine.dispose()
