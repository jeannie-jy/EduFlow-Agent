from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from tests.test_unified_evidence import plan


async def test_open_scope_upgrade_keeps_one_bounded_web_gap_attempt():
    from services.evidence_retrieval import EvidenceRetrievalSession

    session = EvidenceRetrievalSession(topic="Dijkstra", plan=plan(), project_id="project", owner_id="owner",
        constraints={"knowledge_scope": "open", "allow_web_search": True})
    empty = {"status": "no_evidence", "sources": []}
    with (patch.object(session, "_basic", AsyncMock(return_value=empty)),
          patch.object(session, "_enhanced", AsyncMock(return_value=empty)),
          patch("services.gap_retrieval.assess_evidence", AsyncMock(return_value={
              "missing_component_ids": ["g1.c1"], "conflicting_component_ids": []})),
          patch("services.gap_retrieval.retrieve_gap_evidence", AsyncMock(return_value={
              "status": "ok", "sources": [{"content": "web evidence"}], "web_retrieval": {"status": "ok"}})) as web):
        await session.retrieve("Dijkstra")
        assert session.upgraded
        result = await session.repair(session.plan, ["g1"], ["g1.c1"], [])
        assert result["sources"] and web.await_count == 1
        assert (await session.repair(session.plan, ["g1"], ["g1.c1"], []))["stop_reason"] == "retrieval_limit"
        assert web.await_count == 1


async def test_no_evidence_notice_is_blocking_without_lesson_grading():
    from agents.nodes import quality_node
    from services.module_quality import review_module

    refusal = {"frames": [{"frame_id": "f_001", "visual_objects": [], "narration": "证据不足"}],
        "citation_audit": {"status": "unverified", "issue_codes": ["no_accepted_facts"]},
        "evidence_gaps": {"status": "no_accepted_facts", "unresolved_questions": [
            {"component_id": "g1.c1", "question": "如何定义贪心策略"}]}}
    with patch("agents.nodes.call_llm_structured", AsyncMock(side_effect=AssertionError("grading refusal"))) as llm:
        result = await quality_node({"dsl": refusal})
        gen = SimpleNamespace(validate=Mock(side_effect=AssertionError("grading empty visuals")))
        _, report = await review_module("frames", gen, refusal, {"constraints": {}}, {})
    assert result["quality_report"]["is_blocking"] and report["status"] == "failed"
    assert {issue["type"] for issue in report["issues"]} == {
        "incomplete_material_evidence", "missing_material_component", "frame_quality"}
    assert report["repair_attempts"] == 0
    llm.assert_not_awaited()


@pytest.mark.parametrize("library,owned", [(True, True), (False, True), (True, False)])
async def test_selected_material_binding_preserves_owner_and_library_boundary(library, owned):
    import uuid

    from services.teacher_library import sync_selected_library_materials

    owner, project, material = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    session = SimpleNamespace(get=AsyncMock(return_value=SimpleNamespace(
        owner_id=owner if owned else uuid.uuid4(), is_library=library)))
    with patch("services.teacher_library.attach_material_to_project", AsyncMock()) as attach:
        if not owned:
            with pytest.raises(PermissionError):
                await sync_selected_library_materials(session, project_id=project, owner_id=owner, material_ids=[str(material)])
        else:
            await sync_selected_library_materials(session, project_id=project, owner_id=owner,
                                                 material_ids=[str(material), str(material)])
    assert attach.await_count == int(library and owned)


@pytest.mark.parametrize("reason,missing,refresh", [
    ("material_components_present_not_independently_verified", [], False),
    ("material_components_present_not_independently_verified", ["g1.c2"], True),
    ("no_new_valid_facts", [], True)])
def test_completed_fact_review_does_not_restart_knowledge(reason, missing, refresh):
    from services.generate_service import _needs_evidence_refresh

    assert _needs_evidence_refresh({"knowledge_graph": {"generation_stop_reason": reason,
        "teaching_evidence_pack": {"missing_component_ids": missing}}}, ["frames", "video"]) is refresh
