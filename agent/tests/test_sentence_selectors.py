import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock, patch

import pytest

from agents.nodes import _apply_material_citation_gate
from generators.frames_generator import FRAMES_OUTPUT_SCHEMA, FramesGenerator
from services.material_citations import citation_catalog_binding
from services.module_dispatcher import _run_module
from services.sentence_selectors import SentenceSelectorRequest
from services.teaching_evidence import ensure_exportable

SOURCE = {"chunk_id": "stack-operation", "source_id": "stack-course", "title": "Stack notes",
          "version": "v1", "locator": "section:1;char:0-72",
          "content": "The stack pop operation removes the top element from the stack."}


def reply(scope, claim="栈弹出操作移除顶部元素"):
    return {"evidence_scope": scope, "frames": [{"frame_id": "f_001", "title": "栈弹出操作",
        "learning_goal": "理解弹出操作", "narration": "MODEL_TEXT_MUST_NOT_BE_USED",
        "citation_support": [{"sentence": 1, "sentence_text": claim, "tag": "E1", "choice": 1}],
        "visual_objects": [], "state_snapshot": {}, "animations": [], "checks": [], "interaction_hooks": []}]}


def test_atomic_choices_construct_narration_without_trusting_parallel_model_text():
    request = SentenceSelectorRequest(FRAMES_OUTPUT_SCHEMA, [SOURCE])
    response = reply(request.scope)
    resolved = request.resolve(response, [SOURCE])
    frame = resolved["frames"][0]
    assert frame["narration"] == "栈弹出操作移除顶部元素【E1】。"
    assert frame["citation_support"][0]["quote_id"].startswith("Q")
    assert "choice" not in frame["citation_support"][0]
    assert response["frames"][0]["narration"] == "MODEL_TEXT_MUST_NOT_BE_USED"
    assert "narration" not in request.schema["properties"]["frames"]["items"]["properties"]
    assert "narration" in FRAMES_OUTPUT_SCHEMA["properties"]["frames"]["items"]["properties"]


def test_section_locator_is_citable_but_cannot_be_claimed_as_a_page():
    from services.material_citations import check_material_citations

    request = SentenceSelectorRequest(FRAMES_OUTPUT_SCHEMA, [SOURCE])
    resolved = request.resolve(reply(request.scope), [SOURCE])
    checked, issues = check_material_citations(resolved, [SOURCE], require_support=True, render=True)
    assert not issues
    assert "解析片段" in checked["frames"][0]["narration"]
    assert "第1页" not in checked["frames"][0]["narration"]
    forged = request.resolve(reply(request.scope, "资料第1页说明栈弹出操作移除顶部元素"), [SOURCE])
    assert any("wrong_page" in issue for issue in check_material_citations(forged, [SOURCE], require_support=True)[1])


@pytest.mark.parametrize("change", ["nonce", "source", "order", "choice", "copied_quote", "two_clauses", "long_claim"])
def test_invalid_or_stale_selection_is_not_silently_rebound(change):
    request = SentenceSelectorRequest(FRAMES_OUTPUT_SCHEMA, [SOURCE])
    response, sources = reply(request.scope), [deepcopy(SOURCE)]
    proof = response["frames"][0]["citation_support"][0]
    if change == "nonce":
        response["evidence_scope"] = "previous-request"
    elif change == "source":
        sources[0]["version"] = "v2"
    elif change == "order":
        proof["sentence"] = 2
    elif change == "choice":
        proof["choice"] = 999
    elif change == "copied_quote":
        proof["quote"] = SOURCE["content"]
    elif change == "two_clauses":
        proof["sentence_text"] = "弹出栈顶；还会移除栈底"
    else:
        proof["sentence_text"] = "a" * 161
    with pytest.raises(ValueError):
        request.resolve(response, sources)


@pytest.mark.asyncio
@pytest.mark.parametrize("supported", [True, False])
async def test_first_module_batch_binds_catalog_and_preserves_checked_failure(supported):
    claim = "栈弹出操作移除顶部元素" if supported else "栈一次弹出5个元素"
    async def select(**kwargs):
        assert "stack-operation" in kwargs["user_message"]
        assert "citation_evidence" in kwargs["user_message"]
        assert "整数choice" in kwargs["user_message"]
        return reply(kwargs["output_schema"]["properties"]["evidence_scope"]["enum"][0], claim)
    call = AsyncMock(side_effect=select)
    kwargs = {"teaching_plan": {"estimated_total_frames": 1}, "knowledge_graph": {"sources": [SOURCE]},
        "user_input": "解释栈的弹出操作", "constraints": {"knowledge_scope": "selected_materials"}, "project_id": "dev"}
    # If initial citations are valid there is no repair call. On rejection we
    # retain that first failure rather than asking a synthetic repair to pass.
    with (patch("agents.llm_client.call_llm_structured", call),
          patch("agents.nodes.quality_node", new=AsyncMock(return_value={"quality_report": {}})),
          patch("agents.nodes._repair_material_citations_once", new=AsyncMock(side_effect=lambda dsl, _: dsl))):
        _, output, issues, error = await _run_module("frames", FramesGenerator(), semaphore=asyncio.Semaphore(1), **kwargs)
    assert call.await_count == 1
    assert output is not None
    if supported:
        assert error is None and not any(issue["severity"] == "high" for issue in issues), issues
        assert output["frames"][0]["sentence_citation_refs"][0]["quote"] == SOURCE["content"]
        ensure_exportable(output)
    else:
        assert error and "引用" in error
        assert any("unsupported_number" in issue["code"] for issue in issues), issues
        assert not output["knowledge_graph"]["sources"]
        assert "5" not in output["frames"][0]["narration"]
        assert output["citation_audit"]["catalog_binding"] == citation_catalog_binding([SOURCE])
        with pytest.raises(ValueError):
            ensure_exportable(output)
        reapplied = _apply_material_citation_gate(output, {"constraints": kwargs["constraints"], "retrieval": {"sources": [SOURCE]}})
        assert reapplied["citation_audit"]["issue_codes"] == output["citation_audit"]["issue_codes"]


@pytest.mark.asyncio
async def test_forged_rejected_module_never_exposes_its_claims_or_visuals():
    unsafe = {"frames": [{"narration": "UNSUPPORTED_CLAIM", "visual_objects": [{"label": "PRIVATE_DATA"}]}],
        "knowledge_graph": {"sources": [SOURCE]}, "citation_audit": {"status": "unverified",
            "catalog_binding": citation_catalog_binding([SOURCE]), "issue_codes": ["frame_0:unsupported_quote"]}}
    generator = AsyncMock()
    generator.generate.return_value = unsafe
    _, output, _, error = await _run_module("frames", generator, semaphore=asyncio.Semaphore(1),
        constraints={"knowledge_scope": "selected_materials"}, knowledge_graph={"sources": [SOURCE]})
    assert error and output["frames"][0]["visual_objects"] == []
    assert "UNSUPPORTED_CLAIM" not in str(output)
    assert "PRIVATE_DATA" not in str(output)
    generator.validate.assert_not_called()


@pytest.mark.asyncio
async def test_invalid_generation_scope_retains_diagnostic_through_module_refusal():
    call = AsyncMock(return_value=reply("old-request"))
    with (patch("agents.llm_client.call_llm_structured", call),
          patch("agents.nodes._repair_material_citations_once", new=AsyncMock(side_effect=lambda dsl, _: dsl))):
        _, output, _, error = await _run_module("frames", FramesGenerator(), semaphore=asyncio.Semaphore(1),
            teaching_plan={"estimated_total_frames": 1}, knowledge_graph={"sources": [SOURCE]},
            constraints={"knowledge_scope": "selected_materials"}, user_input="解释栈弹出操作", project_id="dev")
    assert error and output["citation_generation_audit"]["batches"][0]["reason_code"] == "stale_sentence_selector_request"
    assert output["citation_audit"]["status"] == "unverified"


@pytest.mark.asyncio
async def test_changed_module_catalog_is_still_rejected_with_a_specific_code():
    generator = AsyncMock()
    generator.generate.return_value = {"frames": [{"narration": "claim"}],
        "knowledge_graph": {"sources": [{**SOURCE, "version": "v2"}]}}
    _, output, issues, error = await _run_module("frames", generator, semaphore=asyncio.Semaphore(1),
        constraints={"knowledge_scope": "selected_materials"}, knowledge_graph={"sources": [SOURCE]})
    assert output is None and error
    assert issues[0]["type"] == "citation_catalog_mismatch"


def test_checkpoint_does_not_restore_rejected_catalog_or_clear_current_error():
    from services.material_citations import citation_refusal
    from services.project_persistence import merge_dsl_snapshot

    rejected = citation_refusal({"constraints": {"knowledge_scope": "selected_materials"}}, [SOURCE],
                                ["frame_0:sentence_0:unsupported_quote"])
    original_graph = {"concepts": [{"name": "UNVERIFIED_CONCEPT"}], "sources": [SOURCE]}
    saved = merge_dsl_snapshot({}, rejected, knowledge_graph=original_graph,
        module_outputs={"frames": rejected}, module_errors={"frames": "资料引用未通过核验"})
    assert saved["module_errors"]["frames"] == "资料引用未通过核验"
    assert saved["knowledge_graph"]["sources"] == []
    assert saved["knowledge_graph"]["concepts"] == []
    assert saved["citation_audit"]["issue_codes"] == rejected["citation_audit"]["issue_codes"]
    assert original_graph["sources"] == [SOURCE]
    # A later successful retry still supersedes the old error.
    success = merge_dsl_snapshot(saved, {"citation_audit": {"status": "structure_checked"}},
        knowledge_graph=original_graph, module_outputs={"frames": {"frames": []}}, module_errors={})
    assert "frames" not in success["module_errors"]
    assert success["knowledge_graph"] == original_graph


@pytest.mark.asyncio
async def test_rejected_module_cannot_set_workflow_done():
    import json

    from agents.nodes import modules_node

    rejected = {"frames": [], "citation_audit": {"status": "unverified"}}
    async def events(*args, **kwargs):
        yield {"event": "done", "data": json.dumps({"module_outputs": {"frames": rejected},
            "module_errors": {"frames": "资料引用未通过核验"}})}
    with patch("services.module_dispatcher.dispatch_modules", events):
        result = await modules_node({"project_id": "dev", "selected_modules": ["frames"]})
    assert result["status"] == "citation_unverified"
    assert result["module_errors"]["frames"]
