"""Disposable-DB end-to-end worker and tenant-scope acceptance test.

Run only with EDUFLOW_TEST_DATABASE_URL and EDUFLOW_TEST_DB_DISPOSABLE=1.
The test uses synthetic text and never calls a model or embedding provider.
"""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from db.models import BackgroundJob, BackgroundJobAttempt, Material, User
from services.artifact_store import LocalArtifactStore
from services.knowledge_library import search_library
from services.task_worker import (
    TASK_WORKER_ID,
    _execute_material_index,
    _execute_material_parse,
    _mark_task_failure,
    queue_material_rebuilds,
)
from services.teacher_library import attach_material_to_project, enable_library_material

TEST_URL = os.getenv("EDUFLOW_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_URL or os.getenv("EDUFLOW_TEST_DB_DISPOSABLE") != "1",
    reason="explicit disposable PostgreSQL test database not provided",
)


@pytest.mark.asyncio
@pytest.mark.parametrize("parser_version", ["unstructured-v2", "structured-v3"])
async def test_long_markdown_worker_index_retry_is_idempotent_and_delete_is_zero_recall(tmp_path, monkeypatch, parser_version):
    from config import get_settings

    monkeypatch.setattr(get_settings(), "structured_material_enabled", parser_version == "structured-v3")
    engine = create_async_engine(TEST_URL)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner, other = uuid.uuid4(), uuid.uuid4()
    project, other_project, material = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    unlinked_project = uuid.uuid4()
    store = LocalArtifactStore(tmp_path / "artifacts")
    content = (
        "# 第一章\n银杏检索锚点 是一条原创测试定义。\n"
        + "长文档内容。" * 28_000
        + "\n# 结尾\n尾页独特锚点 是原文最后一节。\n"
    )

    async def copy_fixture(_material, destination: Path) -> None:
        destination.write_text(content, encoding="utf-8")

    try:
        async with sessions() as session:
            for uid, label in ((owner, "owner"), (other, "other")):
                await session.execute(text("""
                    INSERT INTO users (id, email, nickname, password_hash, role)
                    VALUES (:id, :email, :nickname, 'test-only', 'teacher')
                """), {"id": uid, "email": f"{label}-{uid}@isolated.example", "nickname": label})
            for pid, uid in ((project, owner), (other_project, other), (unlinked_project, owner)):
                await session.execute(text("""
                    INSERT INTO projects (id, title, owner_id)
                    VALUES (:id, 'index acceptance', :owner_id)
                """), {"id": pid, "owner_id": str(uid)})
            await session.execute(text("""
                INSERT INTO materials
                    (id, owner_id, original_filename, stored_filename,
                     media_type, size_bytes, status)
                VALUES
                    (:id, :owner_id, 'long-lecture.md', 'long-lecture.md',
                     'text/markdown', :size_bytes, 'uploaded')
            """), {
                "id": material, "owner_id": owner,
                "size_bytes": len(content.encode("utf-8")),
            })
            await session.commit()

        async with sessions() as session:
            await enable_library_material(session, material_id=material, owner_id=owner)
            await attach_material_to_project(
                session, project_id=project, material_id=material, owner_id=owner,
            )
            await session.commit()

        async def run_one(attempt: int) -> None:
            job_id = uuid.uuid4()
            async with sessions() as session:
                session.add(BackgroundJob(
                    id=job_id, owner_id=owner, kind="material_index",
                    idempotency_key=f"{material}:{attempt}",
                    payload={"material_id": str(material), "allow_embedding": False},
                    status="running", worker_id=TASK_WORKER_ID, attempt_count=1,
                ))
                session.add(BackgroundJobAttempt(
                    id=uuid.uuid4(), job_id=job_id, attempt_no=1,
                    worker_id=TASK_WORKER_ID, status="running",
                ))
                await session.commit()
            job = {
                "job_id": str(job_id), "owner_id": str(owner), "attempt_no": 1,
                "payload": {"material_id": str(material), "allow_embedding": False},
            }
            with (
                patch("db.database.async_session_factory", sessions),
                patch("api.materials._copy_material_to", side_effect=copy_fixture),
                patch("services.knowledge_library.generate_embedding") as embedding,
                patch("services.artifact_store.get_artifact_store", return_value=store),
            ):
                await _execute_material_index(job)
            embedding.assert_not_called()
            async with sessions() as session:
                row = await session.get(BackgroundJob, job_id)
                assert row.status == "completed"

        await run_one(1)

        # Upgrade an already published legacy source. Failed backfill must
        # preserve both its preview and current knowledge version.
        with patch("db.database.async_session_factory", sessions):
            assert 0 < await queue_material_rebuilds() <= 10
            assert await queue_material_rebuilds() == 0
        async with sessions() as session:
            row = await session.get(Material, material)
            row.parsed_result = {"raw_text": "old preview", "topics": []}
            row.status = "parsed"
            task = await session.scalar(select(BackgroundJob).where(
                BackgroundJob.kind == "material_parse",
                BackgroundJob.idempotency_key == f"{material}:{parser_version}",
            ))
            task.status = "running"
            task.worker_id = TASK_WORKER_ID
            task.attempt_count = 1
            session.add(BackgroundJobAttempt(
                id=uuid.uuid4(), job_id=task.id, attempt_no=1,
                worker_id=TASK_WORKER_ID, status="running",
            ))
            parse_job = {"job_id": str(task.id), "owner_id": str(owner),
                         "attempt_no": 1, "payload": task.payload, "kind": "material_parse"}
            await session.commit()
        with patch("db.database.async_session_factory", sessions):
            await _mark_task_failure(parse_job, error_class="material_parse_timeout", retryable=False)
        async with sessions() as session:
            row = await session.get(Material, material)
            assert row.status == "parsed" and row.parsed_result["raw_text"] == "old preview"
            assert await session.scalar(text("""
                SELECT count(*) FROM knowledge_versions v JOIN knowledge_sources s ON s.id=v.source_id
                WHERE s.material_id=:id AND v.is_current
            """), {"id": material}) == 1
            from api.materials import parse_material

            user = await session.get(User, owner)
            response = await parse_material(str(material), session=session, current_user=user, _editor=user)
            assert response["status"] == "queued"
            await session.commit()
        async with sessions() as session:
            task = await session.scalar(select(BackgroundJob).where(
                BackgroundJob.kind == "material_parse",
                BackgroundJob.idempotency_key.like(f"{material}:{parser_version}:retry:%"),
            ))
            task.status = "running"
            task.worker_id = TASK_WORKER_ID
            task.attempt_count = 1
            session.add(BackgroundJobAttempt(id=uuid.uuid4(), job_id=task.id, attempt_no=1,
                                            worker_id=TASK_WORKER_ID, status="running"))
            parse_job.update(job_id=str(task.id), payload=task.payload)
            await session.commit()
        with (
            patch("db.database.async_session_factory", sessions),
            patch("api.materials._copy_material_to", side_effect=copy_fixture) as copied,
            patch("services.artifact_store.get_artifact_store", return_value=store),
            patch("services.knowledge_library.generate_embedding") as embedding,
        ):
            await _execute_material_parse(parse_job)
        copied.assert_awaited_once()
        embedding.assert_not_called()
        async with sessions() as session:
            row = await session.get(Material, material)
            assert row.parser_version == parser_version and row.extraction_key
            assert len(row.parsed_result["raw_text"]) == 100_000

        # Indexing must read the complete cache, never download/partition again.
        with patch("services.unstructured_material.extract_document", side_effect=AssertionError("duplicate parse")):
            await run_one(2)
            await run_one(3)

        async with sessions() as session:
            counts = (await session.execute(text("""
                SELECT count(DISTINCT v.id) AS versions, count(c.id) AS chunks
                FROM knowledge_sources s
                JOIN knowledge_versions v ON v.source_id = s.id
                JOIN knowledge_chunks c ON c.version_id = v.id
                WHERE s.material_id = :material
            """), {"material": material})).mappings().one()
            assert counts["versions"] == 1
            assert counts["chunks"] > 100
            with patch("services.knowledge_library._canonical_credential_available", return_value=False):
                tail = await search_library(
                    session, "尾页独特锚点", owner_id=owner, project_id=project,
                    scope_filter="teacher",
                )
                cross_project = await search_library(
                    session, "尾页独特锚点", owner_id=other, project_id=other_project,
                    scope_filter="teacher",
                )
                unlinked = await search_library(
                    session, "尾页独特锚点", owner_id=owner, project_id=unlinked_project,
                    scope_filter="teacher",
                )
            assert tail and tail[0]["title"] == "long-lecture.md"
            assert tail[0]["locator"].startswith("section:1" if parser_version == "structured-v3" else "section:2")
            assert cross_project == []
            assert unlinked == []
            from api.materials import delete_material

            record = await session.get(Material, material)
            extraction_key = record.extraction_key
            user = await session.get(User, owner)
            with patch("api.materials.get_artifact_store", return_value=store):
                await delete_material(str(material), session=session, current_user=user, _editor=user)
            await session.commit()
            assert not (store.root / extraction_key).exists()

        async with sessions() as session:
            with patch("services.knowledge_library._canonical_credential_available", return_value=False):
                assert await search_library(
                    session, "尾页独特锚点", owner_id=owner, project_id=project,
                    scope_filter="teacher",
                ) == []
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("EDUFLOW_TEST_CANDIDATE_EXCHANGE"), reason="real candidate envelope not provided")
async def test_real_candidate_store_handoff_indexes_once_and_rejects_tampering(tmp_path):
    from scripts.candidate_document_exchange import implementation_hashes, load_exchange
    from services.knowledge_library import index_source
    from services.unstructured_material import chunks_from_document, load_document_artifact

    path = Path(os.environ["EDUFLOW_TEST_CANDIDATE_EXCHANGE"])
    expected = os.environ["EDUFLOW_TEST_CANDIDATE_EXCHANGE_SHA256"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected
    store = LocalArtifactStore(tmp_path / "candidate-store")
    key = "candidate-exchanges/mst.json"
    stored = await store.put_file(key, path, "application/json")
    options = {"expected_sha256": expected,
               "source_sha256": "3e25c3f3e754ba2184c6a3088c6e07fcc269447f9708e098b6764120cf1e71ec",
               "implementation": implementation_hashes(), "max_bytes": 8 * 1024 * 1024}
    assert stored.sha256 == expected
    document = await load_exchange(store, key, **options)
    assert len(document["sections"]) == 23 and document["sections"][-1]["locator"] == "page:23"
    with patch("services.artifact_store.get_artifact_store", return_value=store):
        with pytest.raises(ValueError, match="version"):
            await load_document_artifact(key, expected, options["max_bytes"])
    engine = create_async_engine(TEST_URL)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    source_key = f"candidate-handoff:{uuid.uuid4()}"

    async def index(session, version, chunks):
        return await index_source(session, source_key=source_key, scope="builtin",
            title="隔离MST候选", version=version, chunks=chunks, allow_embedding=False,
            publish=True, review_status="approved", metadata={"candidate_only": True})

    try:
        with patch("services.knowledge_library.generate_embedding", side_effect=AssertionError("paid call")):
            async with sessions() as session:
                old = await index(session, "legacy-fixture", [{"content": "旧版合成占位正文",
                    "section": "旧页", "locator": "page:1;char:0-9"}])
                await session.commit()
            # An appended byte changes the envelope SHA. Reject before any
            # new index transaction; the old current version remains intact.
            (store.root / key).write_bytes(path.read_bytes() + b" ")
            with pytest.raises(ValueError, match="mismatch"):
                await load_exchange(store, key, **options)
            async with sessions() as reader:
                assert await reader.scalar(text("""
                    SELECT id FROM knowledge_versions WHERE source_id=:id AND is_current
                """), {"id": uuid.UUID(old["source_id"])}) == uuid.UUID(old["version_id"])
            await store.put_file(key, path, "application/json")
            # Do not partition again: load the persisted source/profile-bound
            # envelope and index its existing page chunks.
            with patch("services.unstructured_material.extract_document", side_effect=AssertionError("reparse")):
                document = await load_exchange(store, key, **options)
                chunks = chunks_from_document(document)["chunks"]
                async with sessions() as writer:
                    result = await index(writer, expected, chunks)
                    await writer.commit()
                async with sessions() as writer:
                    retry = await index(writer, expected, chunks)
                    assert not retry["indexed"] and retry["version_id"] == result["version_id"]
                    await writer.commit()
            async with sessions() as reader:
                with patch("services.knowledge_library._canonical_credential_available", return_value=False):
                    found = await search_library(reader, "Further reading")
                assert any(row["source_key"] == source_key and row["locator"].startswith("page:23;")
                           for row in found)
                await reader.execute(text("DELETE FROM knowledge_sources WHERE id=:id"),
                                     {"id": uuid.UUID(result["source_id"])})
                await reader.commit()
            await store.delete(key)
            async with sessions() as reader:
                with patch("services.knowledge_library._canonical_credential_available", return_value=False):
                    found = await search_library(reader, "Further reading")
                assert all(row["source_key"] != source_key for row in found)
            with pytest.raises(FileNotFoundError):
                await load_exchange(store, key, **options)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_staged_version_and_failed_publication_keep_old_citation_rows():
    """Observe transaction visibility from another connection, not ORM state."""
    from services.knowledge_library import index_source, publish_version

    engine = create_async_engine(TEST_URL)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    key = f"rollback-fixture:{uuid.uuid4()}"
    marker = "版本切换测试锚点"
    old_chunks = [{"section": "旧页", "locator": "page:1;char:0-20",
                   "content": f"{marker}：旧版保留原始引用。"}]
    new_chunks = [{"section": "新页", "locator": "page:2;char:0-20",
                   "content": f"{marker}：新版拥有不同正文。"}]

    async def visible_version():
        async with sessions() as reader:
            with patch("services.knowledge_library._canonical_credential_available", return_value=False):
                rows = await search_library(reader, marker)
            return [row["version"] for row in rows if row["source_key"] == key]

    async def create(session, version, chunks, publish=False):
        return await index_source(session, source_key=key, scope="builtin", title="事务隔离夹具",
                                  version=version, chunks=chunks, allow_embedding=False,
                                  publish=publish, review_status="approved")

    try:
        with patch("services.knowledge_library.generate_embedding",
                   side_effect=AssertionError("offline test must not call embeddings")):
            async with sessions() as session:
                old = await create(session, "old", old_chunks, publish=True)
                await session.commit()
            assert await visible_version() == ["old"]
            # Failure after the first chunk was inserted must not persist a
            # partial new version or invalidate the previous published one.
            async with sessions() as session:
                with pytest.raises(KeyError):
                    await create(session, "broken", [new_chunks[0], {"locator": "page:3"}], publish=True)
                await session.rollback()
            async with sessions() as reader:
                assert await reader.scalar(text("""
                    SELECT count(*) FROM knowledge_versions WHERE source_id=:id AND version='broken'
                """), {"id": uuid.UUID(old["source_id"])}) == 0
            assert await visible_version() == ["old"]

            async with sessions() as session:
                staged = await create(session, "new", new_chunks)
                await session.commit()
            assert await visible_version() == ["old"]
            async with sessions() as writer:
                await publish_version(writer, source_id=uuid.UUID(old["source_id"]),
                                      version_id=uuid.UUID(staged["version_id"]))
                assert await visible_version() == ["old"]  # not yet committed
                await writer.rollback()
            assert await visible_version() == ["old"]
            async with sessions() as writer:
                await publish_version(writer, source_id=uuid.UUID(old["source_id"]),
                                      version_id=uuid.UUID(staged["version_id"]))
                await writer.commit()
            assert await visible_version() == ["new"]

            async with sessions() as reader:
                # Historical version/chunk rows survive switching current
                # retrieval, keeping old page citations resolvable by ID.
                prior = (await reader.execute(text("""
                    SELECT v.is_current, c.locator, c.content
                    FROM knowledge_versions v JOIN knowledge_chunks c ON c.version_id=v.id
                    WHERE v.id=:id
                """), {"id": uuid.UUID(old["version_id"])})).mappings().one()
                assert not prior["is_current"]
                assert prior["locator"] == old_chunks[0]["locator"]
                assert prior["content"] == old_chunks[0]["content"]
                retry = await create(reader, "new", new_chunks, publish=True)
                assert not retry["indexed"] and retry["version_id"] == staged["version_id"]
                await reader.commit()
            async with sessions() as writer:
                with pytest.raises(ValueError, match="cannot be overwritten"):
                    await create(writer, "old", new_chunks, publish=True)
                await writer.rollback()
            assert await visible_version() == ["new"]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_worker_reparse_retains_exact_originals_for_rollback_until_owner_deletion(tmp_path, monkeypatch):
    import json

    from config import get_settings
    from services.knowledge_library import publish_version
    from services.material_extractions import extraction_keys
    from services.unstructured_material import load_document_artifact

    monkeypatch.setattr(get_settings(), "material_parse_execution_mode", "native")
    engine = create_async_engine(TEST_URL)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner, material_id = uuid.uuid4(), uuid.uuid4()
    store = LocalArtifactStore(tmp_path / "artifacts")
    snapshots, versions = [], []
    content = ""

    async def copy_fixture(_material, destination):
        destination.write_text(content, encoding="utf-8")

    async def running_job(kind, payload, sequence):
        jid = uuid.uuid4()
        async with sessions() as session:
            session.add(BackgroundJob(id=jid, owner_id=owner, kind=kind, payload=payload,
                idempotency_key=f"retention:{material_id}:{sequence}:{kind}",
                status="running", worker_id=TASK_WORKER_ID, attempt_count=1))
            session.add(BackgroundJobAttempt(id=uuid.uuid4(), job_id=jid, attempt_no=1,
                worker_id=TASK_WORKER_ID, status="running"))
            await session.commit()
        return {"job_id": str(jid), "owner_id": str(owner), "attempt_no": 1, "payload": payload}

    try:
        async with sessions() as session:
            await session.execute(text("""
                INSERT INTO users (id,email,nickname,password_hash,role)
                VALUES (:id,:email,'retention','test-only','teacher')
            """), {"id": owner, "email": f"{owner}@isolated.example"})
            session.add(Material(id=material_id, owner_id=owner, original_filename="versions.md",
                stored_filename="versions.md", media_type="text/markdown", size_bytes=100, status="uploaded"))
            await session.commit()
            await enable_library_material(session, material_id=material_id, owner_id=owner)
            await session.commit()
        with (
            patch("db.database.async_session_factory", sessions),
            patch("api.materials._copy_material_to", side_effect=copy_fixture),
            patch("services.artifact_store.get_artifact_store", return_value=store),
            patch("services.knowledge_library.generate_embedding", side_effect=AssertionError("paid call")),
        ):
            for sequence, parser in enumerate(("unstructured-v2", "structured-v3")):
                monkeypatch.setattr(get_settings(), "structured_material_enabled", parser == "structured-v3")
                content = f"# 定义\n版本原文锚点：第{sequence}版完整说明。\n"
                parse_job = await running_job("material_parse", {
                    "material_id": str(material_id), "parser_version": parser}, sequence)
                await _execute_material_parse(parse_job)
                async with sessions() as session:
                    row = await session.get(Material, material_id)
                    document = await load_document_artifact(row.extraction_key, row.extraction_sha256, 1_000_000)
                    assert document["parser_version"] == parser
                    encoded = (store.root / row.extraction_key).read_bytes()
                    assert hashlib.sha256(encoded).hexdigest() == row.extraction_sha256
                    snapshots.append((row.extraction_key, row.extraction_sha256, encoded))
                index_job = await running_job("material_index", {
                    "material_id": str(material_id), "allow_embedding": False}, sequence)
                with patch("services.unstructured_material.extract_document", side_effect=AssertionError("reparse")):
                    await _execute_material_index(index_job)
                async with sessions() as session:
                    versions.append((await session.execute(text("""
                        SELECT v.source_id,v.id FROM knowledge_versions v JOIN knowledge_sources s ON s.id=v.source_id
                        WHERE s.material_id=:id AND v.is_current
                    """), {"id": material_id})).one())

            assert versions[0].id != versions[1].id
            for key, digest, encoded in snapshots:
                assert (store.root / key).read_bytes() == encoded
                assert await load_document_artifact(key, digest, 1_000_000) == json.loads(encoded)
            async with sessions() as session:
                await publish_version(session, source_id=versions[0].source_id, version_id=versions[0].id)
                await session.commit()
                assert await session.scalar(text("SELECT is_current FROM knowledge_versions WHERE id=:id"),
                                            {"id": versions[0].id})
                row = await session.get(Material, material_id)
                assert set(extraction_keys(row)) == {snapshot[0] for snapshot in snapshots}
                from api.materials import delete_material

                user = await session.get(User, owner)
                with patch("api.materials.get_artifact_store", return_value=store):
                    await delete_material(str(material_id), session=session, current_user=user, _editor=user)
                await session.commit()
                assert await session.scalar(text("""
                    SELECT count(*) FROM knowledge_versions WHERE source_id=:id
                """), {"id": versions[0].source_id}) == 0
            for key, _, _ in snapshots:
                assert not (store.root / key).exists()
    finally:
        await engine.dispose()
