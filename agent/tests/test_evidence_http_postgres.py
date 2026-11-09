"""Real HTTP/PG contracts; actor/provider boundaries controlled, no generation."""

import json
import os
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from db.models import ExportJobModel, Frame, Project, User, UserConsent

TEST_URL = os.getenv("EDUFLOW_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_URL or os.getenv("EDUFLOW_TEST_DB_DISPOSABLE") != "1", reason="explicit disposable PostgreSQL required")


@pytest.fixture
async def http_fixture():
    from api.auth import get_current_user
    from db.database import get_readonly_session, get_session
    from main import create_app

    engine = create_async_engine(TEST_URL)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    user = User(id=uuid.uuid4(), email=f"{uuid.uuid4()}@isolated.invalid", nickname="HTTP fixture",
                password_hash="disabled", role="teacher")
    project = Project(id=uuid.uuid4(), title="Synthetic queue", owner_id=str(user.id), status="draft")
    async with sessions() as db:
        db.add(user)
        await db.flush()
        db.add(project)
        await db.commit()

    async def session():
        async with sessions() as db:
            try:
                yield db
                await db.commit()
            except Exception:
                await db.rollback()
                raise

    app = create_app()
    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_readonly_session] = session
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        with patch("db.database.async_session_factory", sessions), patch("api.export._get_redis", AsyncMock(return_value=None)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://fixture.invalid") as client:
                yield client, sessions, user, project
    finally:
        async with sessions() as db:
            saved = await db.get(Project, project.id)
            if saved:
                await db.delete(saved)
            saved_user = await db.get(User, user.id)
            if saved_user:
                await db.delete(saved_user)
            await db.commit()
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["ordinary", "ordinary_keyed", "selected_denied", "selected_allowed"])
async def test_http_generation_admission_preserves_real_consent_and_constraints(http_fixture, mode):
    from api.auth import CURRENT_POLICY_VERSION
    from services.web_policy import normalize_web_policy

    client, sessions, user, project = http_fixture
    constraints = {} if mode.startswith("ordinary") else {
        "knowledge_scope": "selected_materials", "allow_material_model_processing": mode == "selected_allowed"}
    if mode == "selected_allowed":
        async with sessions() as db:
            db.add(UserConsent(id=uuid.uuid4(), user_id=user.id, policy="model_processing",
                               policy_version=CURRENT_POLICY_VERSION))
            await db.commit()
    credentials = AsyncMock(return_value=(None, None))
    with patch("api.generate._request_credentials", credentials):
        response = await client.post(f"/api/projects/{project.id}/generate", json={"constraints": constraints},
                                     headers={"Idempotency-Key": f"fixture-{project.id}"} if mode == "ordinary_keyed" else {})
    assert response.status_code == (428 if mode == "selected_denied" else 202), response.text
    if mode == "selected_denied":
        credentials.assert_not_awaited()
    else:
        credentials.assert_awaited_once()
        assert "stream_id=" in response.json()["stream_url"]
        # Do not open the SSE stream: it would execute the real model workflow.
        async with sessions() as db:
            saved = await db.get(Project, project.id)
            assert saved.dsl_snapshot["constraints"] == normalize_web_policy(constraints)
            assert saved.dsl_snapshot["constraints"]["allow_web_search"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", [False, True])
async def test_http_roundtrip_keeps_interaction_and_refuses_incomplete_export(http_fixture, monkeypatch, missing):
    from config import get_settings
    from services.query_plan import build_query_plan
    from services.teaching_evidence import apply_pack, build_pack, ensure_exportable
    from services.visual_evidence import review_visuals_once

    client, sessions, _, project = http_fixture
    content = "Queue appends items."
    sources = [{"source_id": "http-fixture", "chunk_id": "c1", "version": "v1", "title": "Synthetic queue",
                "locator": f"section:1;char:0-{len(content)}", "content": content}]
    requirements = ["Explain append"] + (["Explain missing rule"] if missing else [])
    plan = {"objectives": ["Explain queue"], "query_plan": build_query_plan([{
        "description": "Explain queue", "kind": "material", "requirements": requirements,
        "premises": [], "queries": ["queue append"]}], "Explain queue")}
    pack = build_pack([{"statement": content, "premises": [], "goal_ids": ["g1"], "component_ids": ["g1.c1"],
                        "evidence_refs": [{"tag": "E1", "quote": content}]}], sources, plan)
    hooks = [{"type": "button", "param": "reveal", "label": "Show source"}]
    dsl = apply_pack({"schema_version": "1.0", "project_id": str(project.id), "topic": "Explain queue",
        "constraints": {"knowledge_scope": "selected_materials"}, "knowledge_graph": {"sources": sources},
        "frames": [{"frame_id": "f1", "title": "Queue", "learning_goal": "Explain append",
            "fact_ids": [pack["facts"][0]["fact_id"]], "visual_objects": [{"id": "code", "type": "code_block", "code": content}],
            "state_snapshot": {}, "interaction_hooks": hooks, "animations": [], "checks": []}]}, pack, sources)

    async def controlled_review(**kwargs):
        payload = json.loads(kwargs["user_message"])
        return {"review_scope": payload["review_scope"], "reviews": [{"frame_id": f["frame_id"],
            "verdict": "supported", "reason": "Synthetic contract verdict", "suggested_fact_ids": []} for f in payload["frames"]]}

    dsl = await review_visuals_once(dsl, pack, sources, llm_call=controlled_review)
    async with sessions() as db:
        saved = await db.get(Project, project.id)
        saved.dsl_snapshot = dsl
        for i, frame in enumerate(dsl["frames"], 1):
            db.add(Frame(project_id=project.id, frame_id=frame["frame_id"], order_index=i,
                **{k: frame.get(k) for k in ("title", "learning_goal", "narration", "visual_objects", "state_snapshot",
                                             "animations", "interaction_hooks", "checks")}))
        await db.commit()
    response = await client.get(f"/api/projects/{project.id}")
    assert response.status_code == 200, response.text
    reloaded = response.json()["dsl"]
    assert reloaded["frames"][0]["interaction_hooks"] == hooks
    if not missing:
        ensure_exportable(reloaded)
    else:
        assert reloaded["citation_audit"]["status"] != "structure_checked"
        monkeypatch.setattr(get_settings(), "video_public_enabled", True)
        monkeypatch.setattr(get_settings(), "manim_execution_mode", "queue")
        monkeypatch.setattr(get_settings(), "manim_script_mode", "deterministic")
        response = await client.post(f"/api/projects/{project.id}/export/manim", json={})
        assert response.status_code == 409, response.text
        async with sessions() as db:
            assert await db.scalar(select(func.count()).select_from(ExportJobModel).where(
                ExportJobModel.project_id == project.id)) == 0
