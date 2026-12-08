"""Disposable PG only: actual snapshot authorization, idempotency and cascade."""
import os
import uuid
from copy import deepcopy
from unittest.mock import patch

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from db.models import WebEvidenceSnapshot
from services.web_retrieval import persist_snapshots, snapshot_sources

pytestmark = pytest.mark.skipif(not os.getenv("EDUFLOW_TEST_DATABASE_URL") or os.getenv("EDUFLOW_TEST_DB_DISPOSABLE") != "1",
                               reason="explicit disposable PostgreSQL required")


@pytest.mark.asyncio
async def test_snapshot_owner_idempotency_and_project_delete_cascade():
    engine = create_async_engine(os.environ["EDUFLOW_TEST_DATABASE_URL"])
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner, stranger, project = (uuid.uuid4() for _ in range(3))
    rows = snapshot_sources({"url": "https://example.edu/bfs", "raw_content": "BFS processes vertices in discovery order using a first-in first-out queue. " * 2},
                            "2026-10-27T00:00:00+00:00")
    try:
        async with sessions() as session:
            await session.execute(text("INSERT INTO projects(id,title,owner_id) VALUES (:id,'web fixture',:owner)"),
                                  {"id": project, "owner": str(owner)})
            await session.commit()
        with patch("db.database.async_session_factory", sessions):
            with pytest.raises(PermissionError):
                await persist_snapshots(str(project), str(stranger), rows)
            await persist_snapshots(str(project), str(owner), rows)
            later = deepcopy(rows)
            later[0]["web_snapshot"]["fetched_at"] = "2026-10-28T00:00:00+00:00"
            await persist_snapshots(str(project), str(owner), later)
            assert later[0]["web_snapshot"] == rows[0]["web_snapshot"]
        async with sessions() as session:
            stored = list((await session.scalars(select(WebEvidenceSnapshot).where(WebEvidenceSnapshot.project_id == project))).all())
            assert len(stored) == 1 and stored[0].payload["chunks"] == rows
            await session.execute(text("DELETE FROM projects WHERE id=:id"), {"id": project})
            await session.commit()
            assert not (await session.scalars(select(WebEvidenceSnapshot).where(WebEvidenceSnapshot.project_id == project))).all()
    finally:
        async with sessions() as session:
            await session.execute(text("DELETE FROM projects WHERE id=:id"), {"id": project})
            await session.commit()
        await engine.dispose()
