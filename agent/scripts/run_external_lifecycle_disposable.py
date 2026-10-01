"""Demonstrate review, update and withdrawal in a disposable PostgreSQL DB.

Run by streaming this file to ``docker exec -i ... python -``. The exact target
database must already exist; no production source or source fingerprint is edited.
No external HTTP, LLM, or embedding request is made.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

DB_NAME = "eduflow_rag_stage3_20261001"
MARKER = "隔离来源生命周期验证锚点"


async def exercise(url: str) -> dict[str, object]:
    from api.external_sources import (
        AllowlistInput,
        CandidateReview,
        PublicationConfirmation,
        add_external_allowlist,
        publish_external_candidate,
        retire_external_source,
        review_external_candidate,
    )
    from services.external_sources import ExternalFingerprint, record_external_fingerprint
    from services.knowledge_library import search_library

    engine = create_async_engine(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    admin = SimpleNamespace(id=uuid.uuid4())
    source_url = f"https://www.postgresql.org/docs/16/synthetic-{uuid.uuid4().hex}.html"
    confirmation = PublicationConfirmation(
        confirm_source_version=True, confirm_attribution=True,
        confirm_license=True, confirm_original_summary=True,
    )

    async def visible(session):
        with patch("services.knowledge_library._canonical_credential_available", return_value=False):
            return await search_library(session, MARKER)

    try:
        async with sessions() as session:
            await session.execute(text("""
                INSERT INTO users (id, email, nickname, password_hash, role)
                VALUES (:id, :email, 'demo-admin', 'test-only', 'admin')
            """), {"id": admin.id, "email": f"demo-{admin.id}@isolated.example"})
            await session.commit()
        async with sessions() as session:
            allowlisted = await add_external_allowlist(
                AllowlistInput(
                    url=source_url, institution="Synthetic test fixture",
                    license_note="No copied content; disposable lifecycle demo",
                ), session, admin,
            )
            allowlist_id = uuid.UUID(allowlisted["id"])
            first = await record_external_fingerprint(
                session, allowlist_id=allowlist_id,
                fingerprint=ExternalFingerprint(
                    checksum=hashlib.sha256(b"synthetic-v1").hexdigest(),
                    fetched_at=datetime.now(UTC), etag='"v1"', last_modified=None,
                ),
            )
            assert first and first.status == "pending"
            assert await visible(session) == []
            await review_external_candidate(
                first.id, CandidateReview(
                    title="Synthetic test summary", section="11.2 synthetic",
                    document_version="16.0-demo", author="Local test",
                    license="synthetic", published_at=None,
                    summary=f"{MARKER}：第一版由测试脚本编写的原创摘要，仅用于验证发布后的检索可见性。",
                ), session, admin,
            )
            assert await visible(session) == []
            published_v1 = await publish_external_candidate(first.id, confirmation, session, admin)
            assert published_v1["status"] == "published"
            found_v1 = await visible(session)
            assert len(found_v1) == 1 and found_v1[0]["version"].startswith("16.0-demo:")
            await session.commit()

        async with sessions() as session:
            changed = await record_external_fingerprint(
                session, allowlist_id=allowlist_id,
                fingerprint=ExternalFingerprint(
                    checksum=hashlib.sha256(b"synthetic-v2").hexdigest(),
                    fetched_at=datetime.now(UTC), etag='"v2"', last_modified=None,
                ),
            )
            assert changed and changed.status == "pending"
            assert await visible(session) == []  # old release withdrawn on change
            await review_external_candidate(
                changed.id, CandidateReview(
                    title="Synthetic test summary", section="11.2 synthetic",
                    document_version="16.1-demo", author="Local test",
                    license="synthetic", published_at=None,
                    summary=f"{MARKER}：第二版由测试脚本编写并重新审核，仅用于验证更新后的检索切换。",
                ), session, admin,
            )
            published_v2 = await publish_external_candidate(changed.id, confirmation, session, admin)
            assert published_v2["status"] == "published"
            found_v2 = await visible(session)
            assert len(found_v2) == 1 and found_v2[0]["version"].startswith("16.1-demo:")
            await session.commit()

        async with sessions() as session:
            await retire_external_source(allowlist_id, session, admin)
            await session.commit()
            assert await visible(session) == []
        return {
            "database": DB_NAME, "synthetic_source": source_url,
            "initial_version_visible": True,
            "changed_version_pending_hides_old": True,
            "reviewed_replacement_visible": True,
            "retirement_zero_recall": True,
            "paid_calls": 0,
        }
    finally:
        await engine.dispose()


def main() -> None:
    source = make_url(os.environ["DATABASE_URL"])
    if source.database != "eduflow":
        raise RuntimeError("Unexpected source database")
    target = source.set(database=DB_NAME)
    environment = {**os.environ, "DATABASE_URL": target.render_as_string(hide_password=False)}
    subprocess.run(["alembic", "upgrade", "head"], env=environment, check=True)
    print(json.dumps(asyncio.run(exercise(environment["DATABASE_URL"])), ensure_ascii=False))


if __name__ == "__main__":
    main()
