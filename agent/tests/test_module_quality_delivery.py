"""Regression coverage for the shared module gate and scoped delivery."""

from __future__ import annotations

import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from services.module_dispatcher import _run_module
from services.module_quality import TEXT_CRITERIA
from services.teaching_evidence import digest


def _context(**changes):
    return {"teaching_plan": {"objectives": ["Explain the example"]}, "knowledge_graph": {},
            "user_input": "example", "constraints": {}, "project_id": "test",
            "existing_outputs": {}, **changes}


@pytest.mark.parametrize("module_id", [*TEXT_CRITERIA, "frames", "video", "sandbox", "interactive_demo"])
@pytest.mark.parametrize("blocked", [False, True])
async def test_each_module_must_pass_its_quality_gate(module_id, blocked, monkeypatch):
    frames = {"frames": [{"frame_id": "f1"}], "artifact_version": "v1"}
    outputs = {
        "frames": frames,
        "video": {"status": "ready", "storyboard": [{"frame_id": "f1"}],
                  "source_dsl_sha256": digest(frames), "source_frames_version": "v1"},
        "sandbox": {"full_solution": "print(1)", "language": "python"},
        "interactive_demo": {"code": "const InteractiveDemo = () => <div/>;"},
    }
    output = outputs.get(module_id, {"description": "An example"})
    problem = {"severity": "high", "type": "invalid", "description": "Blocked", "repairable": False}
    reviewer = AsyncMock(return_value={"issues": [
        {"path": '["description"]', "objective_index": 0, "severity": "high", "description": "Incorrect"},
    ] if blocked else []})
    monkeypatch.setattr("agents.llm_client.call_llm_structured", reviewer)
    monkeypatch.setattr("agents.nodes.quality_node", AsyncMock(return_value={"quality_report": {
        "is_blocking": blocked, "issues": [problem] if blocked else [],
    }}))
    monkeypatch.setattr("services.module_smoke.verify_module_code", AsyncMock(return_value=problem if blocked else None))
    if module_id == "video" and blocked:
        output["source_dsl_sha256"] = "old-version"
    if module_id in TEXT_CRITERIA and blocked:
        reviewer.side_effect = [
            reviewer.return_value, {"patches": [{"path": '["description"]', "replacement_json": '"same error"'}]},
            reviewer.return_value,
        ]
        if module_id == "comparison":
            reviewer.side_effect = [reviewer.return_value, reviewer.return_value]
        if module_id == "misconception":
            reviewer.side_effect = [reviewer.return_value, {"description": "same error"}, reviewer.return_value]
    gen = SimpleNamespace(generate=AsyncMock(return_value=output), validate=lambda _: [],
                          output_schema={"properties": {key: {} for key in output}})
    reports = {}
    _, produced, _, error = await _run_module(module_id, gen, semaphore=asyncio.Semaphore(1),
        quality_reports=reports, **_context(existing_outputs={"frames": frames}))
    assert bool(error) is blocked
    # Rejected candidates are retained as diagnostics, never released as outputs.
    assert produced is not None
    assert reports[module_id]["status"] == ("failed" if blocked else "passed")
    if module_id in TEXT_CRITERIA and blocked:
        assert reports[module_id]["repair_attempts"] == 1
        assert reviewer.await_count == (2 if module_id == "comparison" else 3)


async def test_text_repair_changes_only_reviewed_path_and_rechecks(monkeypatch):
    original = {"cards": [{"id": "a", "definition": "bad"}, {"id": "b", "definition": "keep"}]}
    path = '["cards", 0, "definition"]'
    llm = AsyncMock(side_effect=[
        {"issues": [{"path": path, "objective_index": 0, "severity": "high", "description": "Incorrect"}]},
        {"patches": [{"path": path, "replacement_json": '"fixed"'}]},
        {"issues": []},
    ])
    monkeypatch.setattr("agents.llm_client.call_llm_structured", llm)
    gen = SimpleNamespace(generate=AsyncMock(return_value=original), validate=lambda _: [], output_schema={
        "type": "object", "properties": {"cards": {"type": "array", "items": {"type": "object",
            "properties": {"id": {"type": "string"}, "definition": {"type": "string"}}}}},
    })
    _, output, _, error = await _run_module("cards", gen, semaphore=asyncio.Semaphore(1), **_context())
    assert error is None
    assert output["cards"] == [{"id": "a", "definition": "fixed"}, original["cards"][1]]
    assert original["cards"][0]["definition"] == "bad"
    assert llm.await_count == 3


async def test_scoped_candidate_cannot_publish_changed_protected_frame(monkeypatch):
    original = {"frames": [{"frame_id": "locked", "narration": "original"}, {"frame_id": "target"}]}
    candidate = deepcopy(original)
    candidate["frames"][0]["narration"] = "changed"
    reflection = AsyncMock()
    monkeypatch.setattr("agents.nodes.reflection_node", reflection)
    monkeypatch.setattr("agents.nodes.quality_node", AsyncMock(return_value={"quality_report": {}}))
    gen = SimpleNamespace(generate=AsyncMock(return_value=candidate), validate=lambda _: [])
    _, output, issues, error = await _run_module(
        "frames", gen, semaphore=asyncio.Semaphore(1), **_context(), frame_context={
            "dsl": original, "regenerate_scope": {"type": "single_frame", "frame_ids": ["target"]},
            "locked_frame_ids": ["locked"],
        },
    )
    assert output is not None and error
    assert any(issue["type"] == "protected_frames_changed" for issue in issues)
    reflection.assert_not_called()


async def test_repaired_frames_are_checked_before_video_dependency_is_released(monkeypatch):
    from generators import registry
    from services.module_dispatcher import dispatch_modules

    first = {"frames": [{"frame_id": "f1", "narration": "bad"}]}
    repaired = {"frames": [{"frame_id": "f1", "narration": "fixed"}]}
    monkeypatch.setattr("agents.nodes.reflection_node", AsyncMock(return_value={"dsl": repaired}))
    quality = AsyncMock(side_effect=[{"quality_report": {"is_blocking": True}}, {"quality_report": {}}])
    monkeypatch.setattr("agents.nodes.quality_node", quality)

    async def prepare_video(existing_outputs, **kwargs):
        frames = existing_outputs["frames"]
        assert frames["frames"] == repaired["frames"]
        assert frames["artifact_version"]
        assert quality.await_count == 2
        return {"status": "ready", "storyboard": frames["frames"],
                "source_dsl_sha256": digest(frames), "source_frames_version": frames["artifact_version"]}

    generators = {
        "frames": SimpleNamespace(display_name="Frames", generate=AsyncMock(return_value=first), validate=lambda _: []),
        "video": SimpleNamespace(display_name="Video", requires=("frames",), generate=prepare_video, validate=lambda _: []),
    }
    monkeypatch.setattr(registry, "get_generator", generators.get)
    events = [event async for event in dispatch_modules("test", {
        **_context(), "knowledge_graph": {"concepts": [{"id": "concept"}]},
    }, ["frames", "video"], persist_result=False,
        existing_outputs={"frames": {"frames": [{"frame_id": "old"}], "artifact_version": "old"}})]
    result = json.loads(events[-1]["data"])
    assert result["module_errors"] is None
    assert result["module_quality"]["frames"]["repair_attempts"] == 1
    assert result["module_outputs"]["video"]["source_dsl_sha256"] == digest(result["module_outputs"]["frames"])


async def test_baseline_conflict_preserves_new_editor_state(monkeypatch):
    from services.project_persistence import (
        FrameVersionConflict,
        frame_baseline,
        require_frame_baseline,
    )

    project = SimpleNamespace(current_version_id=None)
    original = {"frames": [{"frame_id": "f1", "is_locked": False}]}
    locked = {"frames": [{"frame_id": "f1", "is_locked": True}]}
    monkeypatch.setattr("services.project_persistence.load_canonical_project_dsl", AsyncMock(return_value=locked))
    with pytest.raises(FrameVersionConflict):
        await require_frame_baseline(None, project, frame_baseline(project, original))


async def test_missing_code_sandbox_is_retryable_and_never_releases_artifact(monkeypatch):
    monkeypatch.delenv("MODULE_SMOKE_DIR", raising=False)
    gen = SimpleNamespace(generate=AsyncMock(return_value={"code": "const InteractiveDemo = () => <div/>;"}),
                          validate=lambda _: [])
    _, output, issues, error = await _run_module("interactive_demo", gen, semaphore=asyncio.Semaphore(1), **_context())
    assert output is not None and error
    assert issues[0]["type"] == "code_smoke_unavailable" and issues[0]["retryable"]
    gen.generate.assert_awaited_once()


async def test_scoped_generation_keeps_every_requested_id_across_batches(monkeypatch):
    from agents.nodes import generate_frames_dsl

    frames = [{"frame_id": f"f_{index:03}", "title": "old", "narration": "old",
               "visual_objects": [], "state_snapshot": {}} for index in range(14)]
    baseline = {"frames": frames, "parameters": []}
    requests = []

    async def model(**kwargs):
        ids = kwargs["output_schema"]["properties"]["frames"]["items"]["properties"]["frame_id"]["enum"]
        requests.append(ids)
        return {"frames": [{**frame, "title": "revised"} for frame in frames if frame["frame_id"] in ids]}

    monkeypatch.setattr("agents.nodes.finalize_dsl", lambda value, **kwargs: value)
    candidate = (await generate_frames_dsl({
        "user_input": "Explain this",
        "dsl": baseline,
        "regenerate_scope": {"type": "all_frames"},
        "locked_frame_ids": ["f_000"],
    }, llm_call=model))["dsl"]
    assert [len(batch) for batch in requests] == [4, 4, 4, 1]
    assert candidate["frames"][0] == frames[0]
    assert candidate["frames"][-1]["frame_id"] == "f_013"
    assert all(frame["title"] == "revised" for frame in candidate["frames"][1:])


async def test_resume_detects_checkpoint_queued_for_removed_node():
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, START, StateGraph

    from agents.graph import build_graph
    from agents.state import AgentState
    from services.generate_service import _has_retired_checkpoint_task

    saver = MemorySaver()
    previous = StateGraph(AgentState)
    previous.add_node("coder", lambda state: {})
    previous.add_edge(START, "coder")
    previous.add_edge("coder", END)
    config = {"configurable": {"thread_id": "retired-node"}}
    await previous.compile(checkpointer=saver, interrupt_before=["coder"]).ainvoke({"user_input": "example"}, config)
    graph = build_graph(checkpointer=saver)
    snapshot = await graph.aget_state(config)
    assert await _has_retired_checkpoint_task(graph, config, snapshot)
