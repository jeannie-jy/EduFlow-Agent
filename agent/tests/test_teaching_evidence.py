"""Source binding, delivery completeness and export boundary regressions."""

from copy import deepcopy

import pytest

from services.teaching_evidence import apply_pack, build_pack, ensure_exportable, validate_pack


@pytest.fixture
def sources():
    return [{"chunk_id": "c1", "source_id": "lecture", "version": "v1", "title": "lecture.pdf",
             "locator": "page:2;char:0-200", "content": "Dijkstra requires nonnegative edge weights."},
            {"chunk_id": "c2", "source_id": "lecture", "version": "v1", "title": "lecture.pdf",
             "locator": "page:3;char:0-200", "content": "Relaxation updates the tentative distance."}]


def make_pack(sources, *, second_goal=False):
    return build_pack([{
        "statement": "在非负边权条件下，Dijkstra 使用松弛更新暂定距离",
        "premises": ["非负边权"], "goal_ids": ["g1"],
        "evidence_refs": [{"tag": "E1", "quote": sources[0]["content"]},
                          {"tag": "E2", "quote": sources[1]["content"]}],
    }], sources, {"objectives": ["解释前提与松弛"] + (["解释复杂度"] if second_goal else [])})


def artifact(pack, sources):
    return {"constraints": {"knowledge_scope": "selected_materials"},
            "knowledge_graph": {"sources": sources},
            "frames": [{"frame_id": "f1", "narration": "未经支持的新结论",
                        "fact_ids": [pack["facts"][0]["fact_id"]], "visual_objects": []}]}


def test_partial_facts_show_unresolved_questions_and_recheck_without_duplicate_gap_frames(sources):
    pack = make_pack(sources, second_goal=True)
    checked = apply_pack(artifact(pack, sources), pack, sources)
    assert len(checked["frames"]) == 2
    gap = checked["frames"][-1]
    assert gap["state_snapshot"]["evidence_status"] == "missing_evidence"
    assert "解释复杂度" in gap["narration"]
    assert "不足以支持或保证" in gap["narration"]
    assert checked["teaching_plan"]["missing_goal_ids"] == ["g2"]
    assert checked["teaching_plan"]["facts"] == pack["facts"]
    again = apply_pack(checked, pack, sources)
    assert again["frames"] == checked["frames"]
    assert not again["citation_audit"]["rejected_frame_ids"]
    with pytest.raises(ValueError):
        ensure_exportable(again)
    # A marker cannot disguise an arbitrary claim as the canonical gap report.
    checked["frames"][-1]["narration"] = "Fabricated guarantee"
    refused = apply_pack(checked, pack, sources)
    assert gap["frame_id"] in refused["citation_audit"]["rejected_frame_ids"]
    assert "Fabricated guarantee" not in str(refused["frames"])


def test_visible_gap_disappears_only_when_valid_facts_cover_the_remaining_goal(sources):
    plan = {"objectives": ["解释前提与松弛", "解释松弛更新"]}
    first = {"statement": "非负边权条件下使用松弛更新暂定距离", "premises": ["非负边权"], "goal_ids": ["g1"],
             "evidence_refs": [{"tag": "E1", "quote": sources[0]["content"]}, {"tag": "E2", "quote": sources[1]["content"]}]}
    partial = build_pack([first], sources, plan)
    checked = apply_pack(artifact(partial, sources), partial, sources)
    full = build_pack([first, {"statement": "松弛更新暂定距离", "premises": [], "goal_ids": ["g2"],
                               "evidence_refs": [{"tag": "E2", "quote": sources[1]["content"]}]}], sources, plan)
    checked["frames"].append({"frame_id": "second", "fact_ids": [full["facts"][1]["fact_id"]]})
    resolved = apply_pack(checked, full, sources)
    assert [frame["frame_id"] for frame in resolved["frames"]] == ["f1", "second"]
    assert "evidence_gaps" not in resolved
    assert resolved["teaching_plan"]["status"] == "complete"
    ensure_exportable(resolved)


def test_gap_report_keeps_material_components_and_unfinished_simulation_goals(sources):
    from services.query_plan import build_query_plan

    query = build_query_plan([
        {"description": "解释机制", "kind": "material", "requirements": ["前提是什么", "如何更新"],
         "premises": [], "queries": ["update mechanism"]},
        {"description": "手工演示", "kind": "simulation", "requirements": ["演示全过程"],
         "premises": [], "queries": ["trace"]}], "解释机制并手工演示")
    pack = build_pack([{"statement": "要求非负边权", "premises": [], "goal_ids": ["g1"], "component_ids": ["g1.c1"],
                        "evidence_refs": [{"tag": "E1", "quote": sources[0]["content"]}]}], sources, {"query_plan": query})
    checked = apply_pack(artifact(pack, sources), pack, sources)
    gaps = checked["evidence_gaps"]["unresolved_questions"]
    assert {item["component_id"] for item in gaps} == {"g1.c2", "g2"}
    assert "如何更新" in checked["frames"][-1]["narration"]
    assert "手工演示" in checked["frames"][-1]["narration"]
    assert checked["teaching_plan"]["status"] == "incomplete"


def test_source_explanation_after_compiled_summary_does_not_reopen_example_goal(sources):
    from services.query_plan import build_query_plan

    query = build_query_plan([
        {"description": "算法条件", "kind": "material", "requirements": ["边权条件"],
         "premises": [], "queries": ["Dijkstra conditions"]},
        {"description": "示例", "kind": "simulation", "requirements": ["演示"],
         "premises": [], "queries": ["Dijkstra trace"]}], "算法条件及示例")
    pack = build_pack([{"statement": "要求非负边权", "premises": [], "goal_ids": ["g1"],
                        "component_ids": ["g1.c1"], "evidence_refs": [{"tag": "E1", "quote": sources[0]["content"]}]}],
                      sources, {"query_plan": query})
    dsl = artifact(pack, sources)
    dsl["frames"][0]["state_snapshot"] = {"phase": "summary"}
    dsl["frames"].append({"frame_id": "source_note", "fact_ids": [pack["facts"][0]["fact_id"]],
                          "state_snapshot": {"evidence_status": "source_excerpt_view"}})
    dsl["algorithm_trace_compilation"] = {"applied": True, "issues": [], "algorithm": "dijkstra",
                                          "compiled_frame_ids": ["f1"]}
    checked = apply_pack(dsl, pack, sources)
    assert checked["citation_audit"]["status"] == "structure_checked"
    assert "evidence_gaps" not in checked
    dsl["frames"][0]["state_snapshot"] = {"phase": "relax"}
    assert "g2" in apply_pack(dsl, pack, sources)["evidence_gaps"]["missing_goal_ids"]


def test_only_exact_server_gap_frame_avoids_empty_visual_warning(sources):
    from generators.frames_generator import FramesGenerator

    checked = apply_pack(artifact(make_pack(sources, second_goal=True), sources),
                         make_pack(sources, second_goal=True), sources)
    issues = FramesGenerator().validate(checked)
    assert not any("evidence_gap" in issue.get("description", "") for issue in issues)
    checked["frames"][-1]["narration"] = "Arbitrary model content"
    assert any("evidence_gap" in issue.get("description", "") for issue in FramesGenerator().validate(checked))


def test_fact_repair_schema_cannot_return_already_covered_components():
    from services.teaching_evidence import missing_fact_schema

    schema = missing_fact_schema({"missing_component_ids": ["g2.c3"]})
    fields = schema["properties"]["teaching_facts"]["items"]["properties"]
    assert fields["component_ids"]["items"]["enum"] == ["g2.c3"]
    assert fields["goal_ids"]["items"]["enum"] == ["g2"]
    assert set(schema["properties"]) == {"teaching_facts"}


def test_example_provenance_goal_also_requires_terminal_trace():
    from services.teaching_evidence import finish_teaching_trace

    dsl = {"topic": "Dijkstra", "frames": [{"frame_id": "f1"},
        {"frame_id": "f2", "state_snapshot": {"phase": "relax"}}]}
    finished = finish_teaching_trace(dsl, {"goals": [{"kind": "example_provenance"}]})
    assert finished["frames"][-1]["state_snapshot"]["phase"] == "summary"
    assert dsl["frames"][-1]["state_snapshot"]["phase"] == "relax"


@pytest.mark.parametrize("render", [False, True])
def test_stopped_preview_cannot_upgrade_audit_when_every_fact_target_is_covered(sources, render):
    from agents.nodes import _apply_material_citation_gate
    from services.teaching_evidence import partial_pack_dsl

    pack = make_pack(sources)
    preview = partial_pack_dsl(pack, sources, topic="Synthetic", project_id="stopped", reason="budget_exceeded")
    state = {"knowledge_graph": {"sources": sources, "teaching_evidence_pack": pack},
             "retrieval": {"sources": sources}, "constraints": {"knowledge_scope": "selected_materials"}}
    checked = _apply_material_citation_gate(preview, state, render=render)
    assert checked["frames"] and not checked["teaching_plan"]["missing_goal_ids"]
    assert checked["generation_stop_reason"] == "budget_exceeded"
    assert checked["teaching_plan"]["status"] == "incomplete"
    assert checked["citation_audit"]["status"] == "incomplete"
    assert checked["citation_audit"]["issue_codes"] == ["generation_stopped_partial_facts_only"]
    assert apply_pack(checked, pack, sources, render=render) == checked
    with pytest.raises(ValueError, match="生成已停止"):
        ensure_exportable(checked)


@pytest.mark.asyncio
async def test_coder_budget_stop_retains_facts_without_repair_or_export(sources):
    from unittest.mock import AsyncMock, patch

    from generators.frames_generator import FramesGenerator
    from services.model_budget import ModelBudgetExceeded

    pack = make_pack(sources)
    with (patch("agents.nodes._generate_coder_batches", new=AsyncMock(side_effect=ModelBudgetExceeded("stop"))) as batches,
          patch("agents.nodes._repair_material_citations_once", new=AsyncMock(side_effect=AssertionError("extra paid repair")))):
        result = await FramesGenerator().generate(teaching_plan={},
            knowledge_graph={"sources": sources, "teaching_evidence_pack": pack}, user_input="Dijkstra",
            constraints={"knowledge_scope": "selected_materials"}, project_id="partial-test")
    batches.assert_awaited_once()
    assert result["frames"] and result["frames"][0]["fact_ids"] == [pack["facts"][0]["fact_id"]]
    assert "Dijkstra" in result["frames"][0]["narration"]
    assert result["generation_stop_reason"] == "budget_exceeded"
    assert result["citation_audit"]["status"] == "incomplete"
    with pytest.raises(ValueError):
        ensure_exportable(result)
    # Even a later structural recheck cannot turn a stopped run exportable.
    with pytest.raises(ValueError):
        ensure_exportable(apply_pack(result, pack, sources))


@pytest.mark.asyncio
async def test_budget_error_aborts_batches_instead_of_padding_and_continuing():
    from unittest.mock import AsyncMock, patch

    from agents.nodes import _generate_coder_batches
    from services.model_budget import ModelBudgetExceeded

    with patch("agents.nodes._call_coder_with_evidence", new=AsyncMock(side_effect=ModelBudgetExceeded("stop"))) as call:
        with pytest.raises(ModelBudgetExceeded):
            await _generate_coder_batches(user_message="explain", output_schema={"properties": {"frames": {"items": {}}}},
                teaching_plan={"estimated_total_frames": 9}, knowledge_graph={}, constraints={}, user_input="BFS")
    call.assert_awaited_once()


def test_cross_page_fact_preserves_separate_quotes_and_fixed_statement(sources):
    pack = make_pack(sources)
    assert not pack["issues"]
    checked = apply_pack(artifact(pack, sources), pack, sources)
    assert checked["citation_audit"]["status"] == "structure_checked"
    assert "未经支持" not in checked["frames"][0]["narration"]
    assert "【E1】【E2】" in checked["frames"][0]["narration"]
    assert len(checked["teaching_plan"]["facts"][0]["evidence_refs"]) == 2
    assert checked["citation_audit"]["semantic_entailment_verified"] is False
    ensure_exportable(checked)


@pytest.mark.parametrize("change", ["body", "version", "locator", "order", "statement", "span"])
def test_stale_or_tampered_pack_is_rejected(sources, change):
    pack = make_pack(sources)
    if change == "order":
        sources.reverse()
    elif change in {"body", "version", "locator"}:
        sources[0][{"body": "content", "version": "version", "locator": "locator"}[change]] += "changed"
    elif change == "statement":
        pack["facts"][0]["statement"] = "改写结论"
    else:
        pack["facts"][0]["evidence_refs"][0]["end"] -= 1
    with pytest.raises(ValueError):
        validate_pack(pack, sources)


def test_missing_required_goal_preserves_valid_frames_but_blocks_export(sources):
    pack = make_pack(sources, second_goal=True)
    checked = apply_pack(artifact(pack, sources), pack, sources)
    assert checked["frames"]
    assert checked["citation_audit"]["status"] == "incomplete"
    assert checked["teaching_plan"]["missing_goal_ids"] == ["g2"]
    with pytest.raises(ValueError):
        ensure_exportable(checked)


def test_server_preserves_a_premise_without_requiring_model_to_echo_it(sources):
    raw = {"statement": "Dijkstra 使用松弛更新暂定距离", "premises": ["非负边权"], "goal_ids": ["g1"],
           "evidence_refs": [{"tag": "E1", "quote": sources[0]["content"]}, {"tag": "E2", "quote": sources[1]["content"]}]}
    pack = build_pack([raw], sources, {"objectives": ["说明前提与松弛"]})
    assert pack["facts"][0]["statement"].startswith("适用前提：非负边权。")
    assert validate_pack(pack, sources)["facts"] == pack["facts"]


def test_omitted_available_goal_fact_can_be_selected_but_missing_evidence_cannot(sources):
    from services.teaching_evidence import complete_fact_selection

    plan = {"objectives": ["说明前提", "说明松弛", "解释缺证复杂度"]}
    raw = [{"statement": source["content"], "premises": [], "goal_ids": [f"g{i}"],
            "evidence_refs": [{"tag": f"E{i}", "quote": source["content"]}]} for i, source in enumerate(sources, 1)]
    pack = build_pack(raw, sources, plan)
    dsl = artifact(pack, sources)
    selected = complete_fact_selection(dsl, pack)
    assert selected["frames"][0] == dsl["frames"][0]
    assert [f["fact_ids"][0] for f in selected["frames"]] == [fact["fact_id"] for fact in pack["facts"]]
    assert complete_fact_selection(selected, pack) == selected
    assert apply_pack(selected, pack, sources)["citation_audit"]["missing_goal_ids"] == ["g3"]


def test_exact_source_code_excerpt_repairs_line_numbers_without_guessing(sources):
    from services.teaching_evidence import complete_fact_selection

    code = 'def relax():\n    new_distance = distance + weight\n    if new_distance < old_distance:\n        previous = current'
    sources[0]["content"] = code
    pack = build_pack([{"statement": "计算候选距离", "premises": [], "goal_ids": ["g1"],
                       "evidence_refs": [{"tag": "E1", "quote": code}]}], sources, {"objectives": ["计算候选距离"]})
    dsl = artifact(pack, sources)
    frame = dsl["frames"][0]
    frame.update(visual_objects=[{"id": "code", "type": "code_block", "code": code, "highlight_lines": [1]}],
        citation_support=[{"tag": "E1", "quote": "new_distance = distance + weight"}],
        animations=[{"type": "highlight", "target": "code", "params": {"lines": [1]}}])
    result = complete_fact_selection(dsl, pack)
    assert result["frames"][0]["visual_objects"][0]["highlight_lines"] == [2]
    assert result["frames"][0]["animations"][0]["params"]["lines"] == [2]
    for quote, tag, visible in [("invented()", "E1", code),
                                ("new_distance = distance + weight", "E9", code),
                                ("new_distance = distance + weight", "E1", code + '\n    new_distance = distance + weight')]:
        frame["citation_support"] = [{"tag": tag, "quote": quote}]
        frame["visual_objects"][0]["code"] = visible
        assert complete_fact_selection(dsl, pack)["frames"][0]["visual_objects"][0]["highlight_lines"] == [1]


def test_unknown_fact_cannot_become_dependency(sources):
    pack = make_pack(sources)
    dsl = artifact(pack, sources)
    dsl["frames"][0]["fact_ids"] = ["invented"]
    checked = apply_pack(dsl, pack, sources)
    assert len(checked["frames"]) == 1
    assert checked["frames"][0]["state_snapshot"]["evidence_status"] == "missing_evidence"
    assert checked["teaching_plan"]["facts"] == []
    with pytest.raises(ValueError):
        ensure_exportable(checked)


def test_noncontiguous_or_wrong_chunk_quotes_rejected(sources):
    for quote in ("Dijkstra edge weights", sources[1]["content"]):
        raw = {"statement": "非负边权", "premises": [], "goal_ids": ["g1"],
               "evidence_refs": [{"tag": "E1", "quote": quote}]}
        pack = build_pack([raw], sources, {"objectives": ["解释前提"]})
        assert not pack["facts"]
        assert pack["missing_goal_ids"] == ["g1"]


def test_render_is_idempotent_and_edits_invalidate_export(sources):
    pack = make_pack(sources)
    checked = apply_pack(artifact(pack, sources), pack, sources, render=True)
    assert apply_pack(checked, pack, sources, render=True) == checked
    ensure_exportable(checked)
    changed = deepcopy(checked)
    changed["frames"][0]["narration"] += "新事实"
    with pytest.raises(ValueError):
        ensure_exportable(changed)


@pytest.mark.asyncio
async def test_strict_module_cannot_persist_or_feed_unverified_frames():
    import asyncio

    from services.module_dispatcher import _run_module

    class Generator:
        async def generate(self, **kwargs):
            return {"frames": [{"frame_id": "f1", "narration": "没有证据"}]}

        def validate(self, output):
            return []

    _, output, _, error = await _run_module("frames", Generator(), semaphore=asyncio.Semaphore(1),
                                          constraints={"knowledge_scope": "selected_materials"})
    assert output is None and error


@pytest.mark.asyncio
async def test_generator_cannot_replace_the_authorized_source_catalog(sources):
    import asyncio

    from services.module_dispatcher import _run_module

    pack = make_pack(sources)
    checked = apply_pack(artifact(pack, sources), pack, sources)

    class Generator:
        async def generate(self, **kwargs):
            return checked

        def validate(self, output):
            return []

    _, output, _, error = await _run_module("frames", Generator(), semaphore=asyncio.Semaphore(1),
        constraints={"knowledge_scope": "selected_materials"}, knowledge_graph={"sources": []})
    assert output is None and error
