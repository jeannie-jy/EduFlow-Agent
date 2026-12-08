"""Regression cases from the partial module delivery incident."""
import asyncio
import uuid
from contextlib import aclosing
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest


async def test_detail_retains_quiz_and_errors_without_frames(monkeypatch):
    from api.projects import get_project

    snapshot = {"module_outputs": {"quiz": {"questions": []}},
                "module_errors": {"frames": "Evidence incomplete"},
                "selected_modules": ["quiz", "frames"]}
    project = SimpleNamespace(id=uuid.uuid4(), title="Example", status="done",
        audience="students", difficulty="beginner", dsl_snapshot=snapshot,
        current_version_id=None, created_at=None, updated_at=None)
    session = SimpleNamespace(get=AsyncMock(return_value=project),
        execute=AsyncMock(return_value=MagicMock(scalar=lambda: 0)))
    monkeypatch.setattr("api.projects.ensure_project_access", lambda *args: None)
    monkeypatch.setattr("services.project_persistence.load_canonical_project_dsl", AsyncMock(return_value=None))
    result = await get_project(str(project.id), session=session, current_user=None)
    assert result["status"] == "partial"
    assert result["module_outputs"] == snapshot["module_outputs"]
    assert result["dsl"]["module_errors"] == snapshot["module_errors"]


async def test_terminal_producer_finishes_credential_scope_in_own_task(monkeypatch):
    from api.generate import _credentialed_events
    from services import sse_ledger as ledger

    closed = []
    owner = asyncio.current_task()

    async def source():
        try:
            yield {"event": "done", "data": "{}"}
        finally:
            closed.append(asyncio.current_task())

    async def events():
        async with aclosing(_credentialed_events(source(), (None, None))) as scoped:
            async for event in scoped:
                yield event

    async def heartbeat(stream_id, producer_id, stop):
        await stop.wait()

    monkeypatch.setattr(ledger, "_ensure_stream", AsyncMock())
    monkeypatch.setattr(ledger, "_read_events", AsyncMock(return_value=([], False)))
    monkeypatch.setattr(ledger, "_claim", AsyncMock(return_value=True))
    monkeypatch.setattr(ledger, "_append", AsyncMock(side_effect=lambda sid, pid, event: event))
    monkeypatch.setattr(ledger, "_release", AsyncMock())
    monkeypatch.setattr(ledger, "_heartbeat", heartbeat)
    await ledger._produce_durable_sse(events(), stream_id=str(uuid.uuid4()),
                                    project_id=str(uuid.uuid4()), kind="generation")
    assert closed == [owner]


async def test_review_paths_use_constrained_schema_and_equivalent_json(monkeypatch):
    from services.module_quality import _review_text

    call = AsyncMock(return_value={"issues": [{"path": '["cards",0,"definition"]',
        "objective_index": 0, "severity": "high", "description": "Incorrect"}]})
    monkeypatch.setattr("agents.llm_client.call_llm_structured", call)
    path = '["cards", 0, "definition"]'
    issues = await _review_text("cards", {}, {"objectives": ["Explain"]}, {path: ()})
    assert issues[0]["path"] == path
    props = call.call_args.kwargs["output_schema"]["properties"]["issues"]["items"]["properties"]
    assert props["path"]["enum"] == [path]
    assert props["objective_index"]["maximum"] == 0


@pytest.mark.parametrize("replacement", ['包含"引号"和换行\n的说明', ["随机访问", "信道划分"]])
async def test_repair_accepts_typed_values_without_second_json_decode(monkeypatch, replacement):
    from services.module_quality import _repair_fields

    schema = {"type": "array", "items": {"type": "string"}} if isinstance(replacement, list) else {"type": "string"}
    original = {"description": [] if isinstance(replacement, list) else "old"}
    gen = SimpleNamespace(output_schema={"properties": {"description": schema}})
    call = AsyncMock(return_value={"patches": [{"path": '["description"]', "replacement": replacement}]})
    monkeypatch.setattr("agents.llm_client.call_llm_structured", call)
    result = await _repair_fields("cards", gen, original,
        [{"path": '["description"]'}], {"teaching_plan": {}})
    assert result["description"] == replacement
    assert original["description"] != replacement
    variant = call.call_args.kwargs["output_schema"]["properties"]["patches"]["items"]["anyOf"][0]
    assert variant["properties"]["replacement"] == schema


@pytest.mark.parametrize("modules,missing,entry", [
    (["video", "frames"], True, "knowledge"), (["frames"], True, "knowledge"),
    (["comparison"], True, "modules"), (["frames"], False, "modules"),
    (["video"], True, "knowledge"),
])
async def test_retry_refreshes_missing_evidence_before_frames(monkeypatch, modules, missing, entry):
    from services import generate_service as service

    captured = {}

    async def drive(graph, state, config, project_id, **kwargs):
        captured.update(state)
        yield {"event": "done", "data": "{}"}

    monkeypatch.setattr(service, "_get_graph", AsyncMock(return_value=object()))
    monkeypatch.setattr(service, "_drive_graph", drive)
    state = {"actor_id": "owner", "constraints": {"allow_web_search": False},
             "teaching_plan": {"objectives": ["goal"]},
             "knowledge_graph": {"teaching_evidence_pack": {"missing_component_ids": ["g1.c1"] if missing else []}}}
    events = [event async for event in service.run_modules_stream("project", state, modules)]
    assert events[0]["event"] == "done"
    assert captured["workflow_entry"] == entry
    assert captured["actor_id"] == "owner"
    assert captured["constraints"] == state["constraints"]
    expected = [*modules, "frames"] if missing and "video" in modules and "frames" not in modules else modules
    assert captured["selected_modules"] == expected


def test_failed_retry_keeps_prior_successes_partial():
    from services.project_persistence import module_delivery_status

    assert module_delivery_status({"module_outputs": {"quiz": {}}, "module_errors": {"frames": "failed"}}) == "partial"
    assert module_delivery_status({"module_outputs": {}, "module_errors": {"frames": "failed"}}) == "failed"
    assert module_delivery_status({"module_outputs": {"quiz": {}}}) == "done"
