"""The selected-material citation boundary never fabricates support."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from agents.nodes import _apply_material_citation_gate
from agents.workflow_policy import needs_reflection
from services.material_citations import check_material_citations
from services.project_persistence import load_canonical_project_dsl

SOURCES = [
    {"chunk_id": "heap-p3", "source_id": "heap", "title": "5.堆.pdf",
     "locator": "page:3", "version": "sha256:one", "content": "堆是完全二叉树。"},
    {"chunk_id": "heap-p13", "source_id": "heap", "title": "5.堆.pdf",
     "locator": "page:13;char:0-100", "version": "sha256:one",
     "content": "插入时上滤，时间复杂度 O(log n)。"},
]


def _dsl(narration: str):
    return {"frames": [{"frame_id": "f_001", "title": "堆插入",
                        "narration": narration, "visual_objects": [{"id": "v1", "type": "formula"}],
                        "state_snapshot": {}}], "assets": [{"title": "asset"}]}


def test_valid_per_sentence_chunk_citations_render_with_precise_pages():
    checked, issues = check_material_citations(
        _dsl("堆是完全二叉树【E1】。插入可上滤【E2】。"), SOURCES, render=True,
    )
    assert issues == []
    frame = checked["frames"][0]
    assert "《5.堆.pdf》第3页" in frame["narration"]
    assert "《5.堆.pdf》第13页" in frame["narration"]
    assert [item["chunk_id"] for item in frame["citation_refs"]] == ["heap-p3", "heap-p13"]
    assert checked["citation_audit"]["status"] == "locator_checked_not_semantically_verified"


def test_missing_or_wrong_page_or_invented_number_fails_closed():
    examples = (
        ("堆是完全二叉树。", "missing_or_unknown_chunk"),
        ("课件第1页说明堆是完全二叉树【E1】。", "wrong_page"),
        ("插入数值45后上滤【E2】。", "unsupported_number"),
        ("堆是完全二叉树【E9】。", "missing_or_unknown_chunk"),
    )
    for narration, expected in examples:
        _, issues = check_material_citations(_dsl(narration), SOURCES)
        assert any(expected in issue for issue in issues)


def test_hash_uniform_definition_can_be_cited_without_unsourced_probability_formula():
    sources = [{"chunk_id": "hash-p11", "source_id": "hash", "title": "10.散列表.pdf",
                "locator": "page:11", "version": "v1",
                "content": "Every key is equally likely to map to every bucket. "
                           "Keys are mapped independently."}]
    valid = _dsl("课件第11页说每个键等可能映射到每个桶【E1】。不同键的映射彼此独立【E1】。")
    checked, issues = check_material_citations(valid, sources, render=True)
    assert issues == []
    assert checked["citation_audit"]["status"] == "locator_checked_not_semantically_verified"
    assert "《10.散列表.pdf》第11页" in checked["frames"][0]["narration"]
    unsupported = _dsl("每个桶的概率是1/m【E1】。")
    _, issues = check_material_citations(unsupported, sources)
    assert any("unsupported_number" in issue for issue in issues)


def test_unverified_material_frame_is_replaced_and_not_reflected():
    state = {"constraints": {"knowledge_scope": "selected_materials"},
             "retrieval": {"sources": SOURCES}}
    blocked = _apply_material_citation_gate(_dsl("自拟45的插入过程【E2】。"), state)
    assert blocked["citation_audit"]["status"] == "unverified"
    assert blocked["frames"][0]["visual_objects"] == []
    assert blocked["assets"] == []
    assert "引用待核验" in blocked["frames"][0]["title"]
    assert needs_reflection({**state, "dsl": blocked, "quality_report": {"is_blocking": True}}) is False


def test_open_mode_is_not_changed_by_selected_material_gate():
    dsl = _dsl("普通开放讲解。")
    assert _apply_material_citation_gate(dsl, {"constraints": {}, "retrieval": {"sources": SOURCES}}) is dsl


def test_scoped_regeneration_checks_only_new_frames_and_keeps_old_citations():
    dsl = _dsl("堆是完全二叉树【E1】。")
    dsl["frames"].insert(0, {
        "frame_id": "f_000", "title": "旧帧", "narration": "旧版已核验文本（《课件》第2页）。",
        "visual_objects": [], "state_snapshot": {},
    })
    checked, issues = check_material_citations(
        dsl, SOURCES, render=True, frame_ids={"f_001"},
    )
    assert issues == []
    assert checked["frames"][0]["narration"] == dsl["frames"][0]["narration"]
    assert "《5.堆.pdf》第3页" in checked["frames"][1]["narration"]


@pytest.mark.asyncio
async def test_active_read_keeps_refs_only_while_editable_narration_is_unchanged():
    stored = {"frame_id": "f_001", "narration": "堆是完全二叉树（《5.堆.pdf》第3页）。",
              "citation_refs": [{"chunk_id": "heap-p3", "locator": "page:3"}]}
    project = SimpleNamespace(id=uuid.uuid4(), dsl_snapshot={"frames": [stored]})
    row = SimpleNamespace(
        frame_id="f_001", title="堆", learning_goal="", narration=stored["narration"],
        visual_objects=[], state_snapshot={}, animations=[], interaction_hooks=[],
        checks=[], quality_status="ok", is_locked=False,
    )
    query = MagicMock()
    query.scalars.return_value.all.return_value = [row]
    session = MagicMock(execute=AsyncMock(return_value=query))
    current = await load_canonical_project_dsl(project, session)
    assert current["frames"][0]["citation_refs"] == stored["citation_refs"]
    row.narration = "人工编辑后的句子。"
    edited = await load_canonical_project_dsl(project, session)
    assert "citation_refs" not in edited["frames"][0]
    assert edited["citation_audit"]["status"] == "stale_after_frame_edit"
