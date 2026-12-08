"""Synthetic source-visual transport/gate fixtures, not model accuracy proof."""

import json
from copy import deepcopy
from unittest.mock import AsyncMock, patch

import pytest

from services.model_budget import ModelBudgetExceeded
from services.teaching_evidence import apply_pack, build_pack, ensure_exportable
from services.visual_evidence import POLICY, review_visuals_once


def fixture():
    sources = [{"source_id": "synthetic", "chunk_id": "c1", "version": "v1", "title": "Synthetic",
                "locator": "section:1;char:0-20", "content": "Queue appends items."}]
    plan = {"objectives": ["Explain append"]}
    pack = build_pack([{"statement": "队列追加元素", "premises": [], "goal_ids": ["g1"],
                       "evidence_refs": [{"tag": "E1", "quote": sources[0]["content"]}]}], sources, plan)
    frame = {"frame_id": "f1", "title": "Synthetic visual", "fact_ids": [pack["facts"][0]["fact_id"]],
             "visual_objects": [{"id": "claim", "type": "formula", "latex": "X \\Rightarrow Y"}],
             "state_snapshot": {}, "animations": [], "interaction_hooks": [], "checks": []}
    artifact = apply_pack({"schema_version": "1.0", "project_id": "synthetic", "topic": "Explain append",
        "constraints": {"knowledge_scope": "selected_materials"}, "knowledge_graph": {"sources": sources},
        "frames": [frame]}, pack, sources)
    return artifact, pack, sources, plan


def response(kwargs, verdict="supported"):
    payload = json.loads(kwargs["user_message"])
    return {"review_scope": payload["review_scope"], "reviews": [
        {"frame_id": frame["frame_id"], "verdict": verdict, "reason": "Synthetic transport verdict, not entailment"}
        for frame in payload["frames"]]}


@pytest.mark.asyncio
async def test_visual_review_rejects_changed_position_metadata():
    artifact, pack, sources, _ = fixture()
    sources[0].update(content_kind="code", parent_key="a" * 64, block_id="b" * 64, heading_path=[])

    async def review(**kwargs):
        assert json.loads(kwargs["user_message"])["quoted_spans"][0]["canonical_position"]
        sources[0].pop("block_id")
        return response(kwargs)

    checked = await review_visuals_once(artifact, pack, sources, llm_call=review)
    assert checked["visual_evidence_audit"]["reason_code"] == "visual_review_input_changed"


@pytest.mark.asyncio
async def test_exact_supported_review_is_bound_and_survives_citation_rendering():
    artifact, pack, sources, _ = fixture()
    model = AsyncMock(side_effect=lambda **kwargs: response(kwargs))
    checked = await review_visuals_once(artifact, pack, sources, llm_call=model)
    assert model.await_count == 1 and model.await_args.kwargs["max_attempts"] == 1
    payload = json.loads(model.await_args.kwargs["user_message"])
    assert payload["quoted_spans"][0]["quote"] == sources[0]["content"]
    assert payload["quoted_spans"][0]["source_tag"] == "E1"
    assert {key: payload["quoted_spans"][0][key] for key in ("source_id", "chunk_id", "version")} == {
        key: sources[0][key] for key in ("source_id", "chunk_id", "version")}
    assert payload["facts"][0]["fact_id"] == pack["facts"][0]["fact_id"]
    assert checked["visual_evidence_audit"]["status"] == "advisory_supported"
    assert checked["visual_evidence_audit"]["semantic_entailment_verified"] is False
    ensure_exportable(checked)
    ensure_exportable(apply_pack(checked, pack, sources, render=True))


@pytest.mark.asyncio
@pytest.mark.parametrize("anchor", ["missing", "foreign_quote", "source_conflict"])
async def test_final_quality_requires_source_bound_correctness_findings(anchor):
    from agents.nodes import quality_node

    artifact, _, sources, plan = fixture()
    statement = "队列删除元素" if anchor == "source_conflict" else "队列追加元素"
    pack = build_pack([{"statement": statement, "premises": [], "goal_ids": ["g1"],
                        "evidence_refs": [{"tag": "E1", "quote": sources[0]["content"]}]}], sources, plan)
    artifact["frames"][0]["fact_ids"] = [pack["facts"][0]["fact_id"]]
    artifact = apply_pack(artifact, pack, sources)
    checked = await review_visuals_once(
        artifact, pack, sources, llm_call=AsyncMock(side_effect=lambda **kw: response(kw)),
    )
    fact = pack["facts"][0]
    issue = {"severity": "high", "type": "correctness_error", "frame_id": "f1",
             "description": "Review finding"}
    if anchor != "missing":
        issue.update(finding="source_conflict", fact_id=fact["fact_id"], observed_text=fact["statement"],
                     source_quote=sources[0]["content"] if anchor == "source_conflict" else "A different source.")

    async def final_review(**kwargs):
        assert fact["statement"] in kwargs["user_message"]
        assert sources[0]["content"] in kwargs["user_message"]
        assert "removed_state_keys" in kwargs["user_message"]
        assert "source_conflict" in kwargs["system_prompt"]
        return {"scores": {}, "overall_score": 0.5, "issues": [issue], "is_blocking": True}

    with patch("agents.nodes.call_llm_structured", new=final_review):
        result = await quality_node({"dsl": checked, "constraints": checked["constraints"]})

    report = result["quality_report"]
    finding = next(row for row in report["issues"] if row["type"] == "correctness_error")
    assert report["is_blocking"] == (anchor == "source_conflict")
    assert finding["severity"] == ("high" if anchor == "source_conflict" else "medium")


@pytest.mark.asyncio
async def test_final_quality_rejects_tampered_source_frame_before_model_review():
    from agents.nodes import quality_node

    artifact, pack, sources, _ = fixture()
    checked = await review_visuals_once(
        artifact, pack, sources, llm_call=AsyncMock(side_effect=lambda **kw: response(kw)),
    )
    checked["frames"][0]["narration"] = "队列删除元素。"
    with patch("agents.nodes.call_llm_structured", new_callable=AsyncMock) as model:
        result = await quality_node({"dsl": checked, "constraints": checked["constraints"]})
    model.assert_not_awaited()
    assert result["quality_report"]["is_blocking"] is True
    assert result["quality_report"]["evidence_validation"]["failure_type"]


@pytest.mark.asyncio
@pytest.mark.parametrize("change_protected_frame", [False, True])
async def test_final_state_repair_stays_scoped_and_rechecks_quality(change_protected_frame):
    from types import SimpleNamespace

    from services.module_quality import review_module

    artifact, pack, sources, _ = fixture()
    artifact["frames"].append({**deepcopy(artifact["frames"][0]), "frame_id": "f2"})
    visual_review = AsyncMock(side_effect=lambda **kw: response(kw))
    original = await review_visuals_once(artifact, pack, sources, llm_call=visual_review)
    repaired = deepcopy(original)
    repaired["frames"][0]["state_snapshot"] = {"step": "append"}
    if change_protected_frame:
        repaired["frames"][1]["title"] = "Unexpected change"
    repaired = await review_visuals_once(repaired, pack, sources, llm_call=visual_review)
    generator = SimpleNamespace(validate=lambda _: [], generate=AsyncMock(return_value=repaired))
    finding = {"severity": "high", "type": "state_inconsistency", "frame_id": "f1", "description": "Bad state"}
    reviewer = AsyncMock(side_effect=[
        {"quality_report": {"is_blocking": True, "issues": [finding]}},
        {"quality_report": {"is_blocking": False, "issues": []}},
    ])
    with patch("agents.nodes.quality_node", new=reviewer):
        output, report = await review_module("frames", generator, original,
                                             {"constraints": original["constraints"]}, {})
    repair_context = generator.generate.await_args.kwargs["frame_context"]
    assert repair_context["regenerate_scope"] == {"type": "single_frame", "frame_ids": ["f1"]}
    assert repair_context["locked_frame_ids"] == ["f2"]
    assert report["repair_attempts"] == 1
    assert report["status"] == ("failed" if change_protected_frame else "passed")
    assert output["frames"][1] == original["frames"][1]
    assert reviewer.await_count == (1 if change_protected_frame else 2)


def test_source_narration_excerpt_keeps_complete_sentences():
    from services.source_quality import narration_excerpt

    assert narration_excerpt("句子完整。后面一条被省略。", limit=8) == ("句子完整。", True)
    assert narration_excerpt("x" * 500, limit=8) == ("", True)


@pytest.mark.asyncio
async def test_source_alias_keeps_multiple_bound_spans_without_merging_their_authority():
    from services.query_plan import build_query_plan

    artifact, _, sources, plan = fixture()
    plan["query_plan"] = build_query_plan([{"description": "Explain append", "kind": "material",
        "requirements": ["Which operation?", "What object?"], "premises": [], "queries": ["Queue append"]}], "Explain append")
    pack = build_pack([{"statement": text, "premises": [], "goal_ids": ["g1"], "component_ids": [f"g1.c{index}"],
                       "evidence_refs": [{"tag": "E1", "quote": quote, "quote_start": start, "quote_end": end}]}
                      for index, (text, quote, start, end) in enumerate(
                          [("队列追加", "Queue appends", 0, 13), ("追加项", "appends items.", 6, 20)], 1)], sources, plan)
    assert not pack["issues"] and len(pack["facts"]) == 2
    artifact["frames"][0]["fact_ids"] = [fact["fact_id"] for fact in pack["facts"]]
    artifact = apply_pack(artifact, pack, sources)
    model = AsyncMock(side_effect=lambda **kwargs: response(kwargs))
    await review_visuals_once(artifact, pack, sources, llm_call=model)
    payload = json.loads(model.await_args.kwargs["user_message"])
    assert [span["source_tag"] for span in payload["quoted_spans"]] == ["E1", "E1"]
    assert [span["ref_id"] for span in payload["quoted_spans"]] == ["R1", "R2"]
    assert [fact["evidence_ref_ids"] for fact in payload["facts"]] == [["R1"], ["R2"]]


@pytest.mark.asyncio
async def test_changed_source_alias_cannot_reach_visual_reviewer():
    artifact, pack, sources, _ = fixture()
    pack["facts"][0]["evidence_refs"][0]["tag"] = "E2"
    model = AsyncMock()
    with pytest.raises(ValueError):
        await review_visuals_once(artifact, pack, sources, llm_call=model)
    model.assert_not_awaited()


def source_repair_fixture(*, missing=False, simulation=False):
    from services.query_plan import build_query_plan

    artifact, _, sources, plan = fixture()
    goals = [{"description": "Explain append", "kind": "material", "requirements": ["What operation?"],
              "premises": [], "queries": ["Queue append"]}]
    if missing:
        goals[0]["requirements"].append("What additional condition?")
    if simulation:
        goals.append({"description": "Run append", "kind": "simulation", "requirements": ["Show execution"],
                      "premises": [], "queries": ["append execution"]})
    plan["query_plan"] = build_query_plan(goals, "Explain append")
    pack = build_pack([{"statement": "队列追加元素", "premises": [], "goal_ids": ["g1"],
        "component_ids": ["g1.c1"], "evidence_refs": [{"tag": "E1", "quote": sources[0]["content"]}]}], sources, plan)
    assert not pack["issues"]
    artifact["frames"][0]["fact_ids"] = [pack["facts"][0]["fact_id"]]
    return apply_pack(artifact, pack, sources), pack, sources


@pytest.mark.asyncio
async def test_one_source_view_repair_requires_fresh_bound_review_before_export():
    artifact, pack, sources = source_repair_fixture()
    original = deepcopy(artifact)
    inputs = []
    def model_call(**kwargs):
        inputs.append(json.loads(kwargs["user_message"]))
        return response(kwargs, "unsupported" if len(inputs) == 1 else "supported")
    model = AsyncMock(side_effect=model_call)
    checked = await review_visuals_once(artifact, pack, sources, llm_call=model, allow_source_repair=True)
    assert model.await_count == 2 and artifact == original
    assert all(call.kwargs["max_attempts"] == 1 for call in model.await_args_list)
    assert checked["visual_evidence_audit"]["status"] == "advisory_supported"
    repair = checked["visual_evidence_audit"]["repair"]
    assert repair["attempts"] == 1 and repair["initial_review"]["status"] == "rejected"
    frame = checked["frames"][0]
    assert frame["fact_ids"] == original["frames"][0]["fact_ids"]
    assert frame["narration"] == original["frames"][0]["narration"]
    assert frame["visual_objects"][0]["code"] == sources[0]["content"]
    assert "X \\Rightarrow Y" not in str(frame)
    assert inputs[0]["review_scope"] != inputs[1]["review_scope"]
    ensure_exportable(checked)


@pytest.mark.asyncio
@pytest.mark.parametrize("final", ["unsupported", "budget_exceeded"])
async def test_failed_source_view_repair_never_retries_again_or_exports(final):
    artifact, pack, sources = source_repair_fixture()
    calls = []
    def model_call(**kwargs):
        calls.append(kwargs)
        if len(calls) == 2 and final == "budget_exceeded":
            raise ModelBudgetExceeded("no remaining model budget")
        return response(kwargs, "unsupported")
    model = AsyncMock(side_effect=model_call)
    checked = await review_visuals_once(artifact, pack, sources, llm_call=model, allow_source_repair=True)
    assert model.await_count == 2
    assert checked["visual_evidence_audit"]["repair"]["attempts"] == 1
    with pytest.raises(ValueError):
        ensure_exportable(checked)
    if final == "budget_exceeded":
        assert checked["visual_evidence_audit"]["reason_code"] == "budget_exceeded"


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["missing", "simulation", "interaction", "graph"])
async def test_source_view_repair_cannot_replace_missing_facts_or_requested_dynamic_content(scope):
    artifact, pack, sources = source_repair_fixture(missing=scope == "missing", simulation=scope == "simulation")
    if scope == "interaction":
        artifact["frames"][0]["interaction_hooks"] = [{"type": "button", "param": "run"}]
    if scope == "graph":
        artifact["frames"][0]["visual_objects"] = [{"id": "graph", "type": "graph", "nodes": []}]
    model = AsyncMock(side_effect=lambda **kwargs: response(kwargs, "unsupported"))
    checked = await review_visuals_once(artifact, pack, sources, llm_call=model, allow_source_repair=True)
    if scope == "missing":
        assert model.await_count == 2
        assert checked["teaching_evidence_pack"]["missing_component_ids"]
        assert checked["visual_evidence_audit"]["status"] == "rejected"
    else:
        assert model.await_count == 1 and "repair" not in checked["visual_evidence_audit"]
    if scope != "missing":
        assert checked["visual_evidence_audit"]["repair_skip_reason"] == {
            "simulation": "non_material_or_missing_plan",
            "interaction": "interactive_content", "graph": "unsupported_visual_type"}[scope]
    with pytest.raises(ValueError):
        ensure_exportable(checked)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["formula", "state", "title", "asset", "parameter", "constraint", "unknown_policy", "missing_receipt"])
async def test_visual_or_state_changes_cannot_reuse_supported_receipt(change):
    artifact, pack, sources, _ = fixture()
    checked = await review_visuals_once(artifact, pack, sources,
        llm_call=AsyncMock(side_effect=lambda **kwargs: response(kwargs)))
    if change == "formula":
        checked["frames"][0]["visual_objects"][0]["latex"] = "invented guarantee"
    elif change == "state":
        checked["frames"][0]["state_snapshot"] = {"n": 8}
    elif change == "title":
        checked["frames"][0]["title"] = "unreviewed guarantee"
    elif change == "asset":
        checked["assets"] = [{"id": "unreviewed"}]
    elif change == "parameter":
        checked["parameters"] = [{"key": "n", "default_value": 8}]
    elif change == "constraint":
        checked["constraints"]["authoritative_user_definition"] = {"definition": "changed"}
    elif change == "unknown_policy":
        checked["visual_evidence_policy"] = "unknown"
    else:
        del checked["visual_evidence_audit"]
    with pytest.raises(ValueError):
        ensure_exportable(checked)


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", ["unsupported", "uncertain"])
async def test_rejected_frame_loses_untrusted_visuals_states_and_titles_but_keeps_facts(verdict):
    artifact, pack, sources, _ = fixture()
    original = deepcopy(artifact)
    checked = await review_visuals_once(artifact, pack, sources,
        llm_call=AsyncMock(side_effect=lambda **kwargs: response(kwargs, verdict)))
    assert artifact == original
    assert checked["frames"][0]["narration"] == original["frames"][0]["narration"]
    assert checked["frames"][0]["fact_ids"] == original["frames"][0]["fact_ids"]
    assert checked["frames"][0]["visual_objects"] == []
    assert "X \\Rightarrow Y" not in str(checked["frames"])
    assert checked["frames"][0]["state_snapshot"] == {"evidence_status": "visual_unverified"}
    assert checked["visual_evidence_audit"]["status"] == "rejected"
    again = apply_pack(checked, pack, sources, render=True)
    assert again["citation_audit"]["status"] == "incomplete"
    assert again["teaching_plan"]["status"] == "incomplete"
    with pytest.raises(ValueError):
        ensure_exportable(again)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["scope", "missing", "duplicate", "invented", "bad_verdict", "bad_reason", "extra"])
async def test_malformed_review_never_exposes_original_visuals_or_retries(change):
    artifact, pack, sources, _ = fixture()
    def malformed(**kwargs):
        value = response(kwargs)
        if change == "scope":
            value["review_scope"] = "old"
        elif change == "missing":
            value["reviews"] = []
        elif change == "duplicate":
            value["reviews"] *= 2
        elif change == "invented":
            value["reviews"][0]["frame_id"] = "other"
        elif change == "bad_verdict":
            value["reviews"][0]["verdict"] = "trusted"
        elif change == "bad_reason":
            value["reviews"][0]["reason"] = None
        else:
            value["auto_pass"] = True
        return value
    model = AsyncMock(side_effect=malformed)
    checked = await review_visuals_once(artifact, pack, sources, llm_call=model)
    assert model.await_count == 1
    assert checked["visual_evidence_audit"]["status"] == "unavailable"
    assert all(not frame["visual_objects"] for frame in checked["frames"])
    assert checked["teaching_plan"]["facts"] == pack["facts"]
    with pytest.raises(ValueError):
        ensure_exportable(checked)


@pytest.mark.asyncio
async def test_budget_stop_returns_checked_fact_preview_without_further_model_work():
    artifact, pack, sources, _ = fixture()
    model = AsyncMock(side_effect=ModelBudgetExceeded("secret diagnostic"))
    checked = await review_visuals_once(artifact, pack, sources, llm_call=model)
    assert model.await_count == 1
    assert checked["generation_stop_reason"] == "budget_exceeded"
    assert "secret diagnostic" not in str(checked)
    model.reset_mock()
    await review_visuals_once(checked, pack, sources, llm_call=model)
    model.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["too_many_frames", "too_large", "unknown_fact", "duplicate_frame"])
async def test_unbound_or_oversized_inputs_stop_before_provider(change):
    artifact, pack, sources, _ = fixture()
    if change == "too_many_frames":
        artifact["frames"] = [{**deepcopy(artifact["frames"][0]), "frame_id": f"f{i}"} for i in range(33)]
    elif change == "too_large":
        artifact["frames"][0]["visual_objects"][0]["latex"] = "x" * 100_000
    elif change == "unknown_fact":
        artifact["frames"][0]["fact_ids"] = ["unknown"]
    else:
        artifact["frames"] *= 2
    model = AsyncMock(side_effect=AssertionError("unexpected provider call"))
    checked = await review_visuals_once(artifact, pack, sources, llm_call=model)
    model.assert_not_awaited()
    assert checked["generation_stop_reason"] == "visual_review_input_invalid_or_too_large"


@pytest.mark.asyncio
async def test_stale_pack_never_reaches_visual_provider():
    artifact, pack, sources, _ = fixture()
    sources[0]["version"] = "changed"
    model = AsyncMock()
    with pytest.raises(ValueError, match="stale_evidence_catalog"):
        await review_visuals_once(artifact, pack, sources, llm_call=model)
    model.assert_not_awaited()


@pytest.mark.asyncio
async def test_payload_change_during_review_cannot_borrow_old_receipt():
    artifact, pack, sources, _ = fixture()
    async def changed(**kwargs):
        artifact["frames"][0]["title"] = "changed while awaiting"
        return response(kwargs)
    checked = await review_visuals_once(artifact, pack, sources, llm_call=changed)
    assert checked["generation_stop_reason"] == "visual_review_input_changed"
    assert all(not frame["visual_objects"] for frame in checked["frames"])


@pytest.mark.asyncio
async def test_production_frames_generator_runs_visual_veto_after_fact_citation_gate(monkeypatch):
    from generators.frames_generator import FramesGenerator

    artifact, pack, sources, plan = fixture()
    model = AsyncMock(side_effect=lambda **kwargs: response(kwargs, "unsupported"))
    with (patch("agents.nodes._generate_coder_batches", new=AsyncMock(return_value={"frames": artifact["frames"]})),
          patch("agents.llm_client.call_llm_structured", new=model)):
        checked = await FramesGenerator().generate(teaching_plan=plan,
            knowledge_graph={"sources": sources, "teaching_evidence_pack": pack}, user_input="Explain append",
            constraints={"knowledge_scope": "selected_materials"}, project_id="synthetic")
    assert model.await_count == 1
    assert checked["visual_evidence_policy"] == POLICY
    assert checked["visual_evidence_audit"]["status"] == "rejected"
    assert checked["frames"][0]["visual_objects"] == []


@pytest.mark.asyncio
async def test_missing_fact_pack_does_not_add_a_provider_request():
    from agents.nodes import _review_material_visuals

    artifact = {"frames": []}
    with patch("services.visual_evidence.review_visuals_once", new=AsyncMock()) as review:
        assert await _review_material_visuals(artifact, {}) is artifact
    review.assert_not_awaited()


@pytest.mark.asyncio
async def test_production_coder_path_runs_the_same_bound_visual_veto(monkeypatch):
    from agents.nodes import generate_frames_dsl

    artifact, pack, sources, plan = fixture()
    model = AsyncMock(side_effect=lambda **kwargs: response(kwargs, "uncertain"))
    with (patch("agents.nodes._generate_coder_batches", new=AsyncMock(return_value={"frames": artifact["frames"]})),
          patch("agents.llm_client.call_llm_structured", new=model)):
        result = await generate_frames_dsl({"teaching_plan": plan, "knowledge_graph": {"sources": sources, "teaching_evidence_pack": pack},
            "retrieval": {"sources": sources}, "constraints": {"knowledge_scope": "selected_materials"},
            "user_input": "Explain append", "project_id": "synthetic", "coder_batch_mode": True})
    assert model.await_count == 1
    assert result["dsl"]["visual_evidence_audit"]["status"] == "rejected"
    assert result["dsl"]["frames"][0]["visual_objects"] == []


@pytest.mark.asyncio
async def test_no_accepted_facts_never_reaches_visual_provider():
    artifact, _, sources, plan = fixture()
    empty = build_pack([], sources, plan)
    model = AsyncMock(side_effect=AssertionError("unexpected visual call"))
    checked = await review_visuals_once(artifact, empty, sources, llm_call=model)
    model.assert_not_awaited()
    assert checked["generation_stop_reason"] == "no_accepted_facts"
    assert checked["frames"][0]["state_snapshot"]["evidence_status"] == "citation_unverified"


@pytest.mark.asyncio
async def test_module_preserves_reviewed_teacher_constraints():
    import asyncio
    from types import SimpleNamespace

    from services.module_dispatcher import _run_module

    artifact, pack, sources, _ = fixture()
    artifact["constraints"]["difficulty"] = "intermediate"
    checked = await review_visuals_once(artifact, pack, sources,
        llm_call=AsyncMock(side_effect=lambda **kwargs: response(kwargs)))
    gen = SimpleNamespace(generate=AsyncMock(return_value=checked), validate=lambda _value: [])
    _, output, _, error = await _run_module("frames", gen, semaphore=asyncio.Semaphore(1),
        constraints=artifact["constraints"], knowledge_graph={"sources": sources})
    assert error is None
    assert output["constraints"] == artifact["constraints"]
    ensure_exportable(output)


@pytest.mark.asyncio
@pytest.mark.parametrize("tamper", [False, True])
async def test_focused_retry_reuses_bound_frames_without_losing_teacher_constraints(tamper):
    from types import SimpleNamespace

    from services.module_dispatcher import dispatch_modules

    artifact, pack, sources, plan = fixture()
    artifact["constraints"]["difficulty"] = "intermediate"
    checked = await review_visuals_once(artifact, pack, sources,
        llm_call=AsyncMock(side_effect=lambda **kwargs: response(kwargs)))
    if tamper:
        checked["constraints"]["difficulty"] = "changed"
    generate = AsyncMock(return_value=checked)
    generator = SimpleNamespace(generate=generate, validate=lambda _value: [], requires=(), display_name="Frames")
    state = {"teaching_plan": plan, "constraints": artifact["constraints"],
        "knowledge_graph": {"sources": sources, "teaching_evidence_pack": pack}}
    with (patch("generators.registry.get_generator", return_value=generator),
          patch("services.module_dispatcher.persist_module_checkpoint", new=AsyncMock()),
          patch("agents.nodes.knowledge_node", new=AsyncMock(side_effect=AssertionError("extra retrieval")))):
        events = [event async for event in dispatch_modules("synthetic", state, [],
            persist_result=False, existing_outputs={"frames": checked})]
    assert events
    assert generate.await_count == int(tamper)


@pytest.mark.asyncio
async def test_persisted_frame_reload_preserves_reviewed_example_provenance():
    import uuid
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from services.project_persistence import load_canonical_project_dsl

    artifact, pack, sources, _ = fixture()
    frame = artifact["frames"][0]
    frame["learning_goal"] = "Explain append"
    frame["example_provenance"] = {"kind": "constructed", "label": "构造示意"}
    checked = await review_visuals_once(artifact, pack, sources,
        llm_call=AsyncMock(side_effect=lambda **kwargs: response(kwargs)))
    stored = checked["frames"][0]
    row = SimpleNamespace(**{key: deepcopy(stored[key]) for key in (
        "frame_id", "title", "learning_goal", "narration", "visual_objects", "state_snapshot",
        "animations", "interaction_hooks", "checks")}, quality_status="ok", is_locked=False)
    query = MagicMock()
    query.scalars.return_value.all.return_value = [row]
    session = MagicMock(execute=AsyncMock(return_value=query))
    project = SimpleNamespace(id=uuid.uuid4(), dsl_snapshot=checked)
    reloaded = await load_canonical_project_dsl(project, session)
    assert reloaded["frames"][0]["example_provenance"] == stored["example_provenance"]
    ensure_exportable(reloaded)
    row.visual_objects = []
    edited = await load_canonical_project_dsl(project, session)
    with pytest.raises(ValueError):
        ensure_exportable(edited)


@pytest.mark.asyncio
@pytest.mark.parametrize("change_visual", [False, True])
async def test_export_rechecks_final_compiled_visual_payload(change_visual):
    from api.export import _prepare_dsl_for_export

    artifact, pack, sources, _ = fixture()
    checked = await review_visuals_once(artifact, pack, sources,
        llm_call=AsyncMock(side_effect=lambda **kwargs: response(kwargs)))

    def compile_storyboard(dsl):
        result = deepcopy(dsl)
        if change_visual:
            result["frames"][0]["visual_objects"][0]["latex"] = "UNREVIEWED_EXPORT_FORMULA"
        result["video_storyboard_report"] = {"compiled": True}
        return result

    with (patch("tools.finalize_dsl.finalize_dsl", side_effect=lambda dsl, **kwargs: deepcopy(dsl)),
          patch("tools.compile_video_storyboard.compile_video_storyboard", side_effect=compile_storyboard)):
        if change_visual:
            with pytest.raises(ValueError):
                _prepare_dsl_for_export(checked)
        else:
            prepared = _prepare_dsl_for_export(checked)
            assert prepared["video_storyboard_report"]["compiled"]
            ensure_exportable(prepared)


@pytest.mark.asyncio
@pytest.mark.parametrize("kinds", [["material"], ["material", "simulation"], []])
async def test_every_coder_batch_preserves_material_vs_simulation_intent(kinds):
    from agents.nodes import _generate_coder_batches

    model = AsyncMock(return_value={"frames": []})
    await _generate_coder_batches(user_message="Explain BFS source",
        output_schema={"properties": {"frames": {"items": {}}}},
        teaching_plan={"estimated_total_frames": 6},
        knowledge_graph={"teaching_evidence_pack": {"goals": [{"kind": kind} for kind in kinds]}},
        constraints={}, user_input="Explain BFS source", llm_call=model)
    assert model.await_count == 2
    for call in model.await_args_list:
        prompt = call.kwargs["user_message"]
        if kinds == ["material"]:
            assert "不因算法主题强制生成主执行图" in prompt
            assert "主图 visual_object 必须" not in prompt
        else:
            assert "主图 visual_object 必须" in prompt
        assert "cells与state_snapshot中的values须逐项一致" in prompt


@pytest.mark.asyncio
async def test_module_rejects_visually_unsupported_lesson_without_discarding_facts():
    import asyncio
    from types import SimpleNamespace

    from services.module_dispatcher import _run_module

    artifact, pack, sources, _ = fixture()
    checked = await review_visuals_once(artifact, pack, sources,
        llm_call=AsyncMock(side_effect=lambda **kwargs: response(kwargs, "unsupported")))
    gen = SimpleNamespace(generate=AsyncMock(return_value=checked), validate=lambda _value: [])
    _, output, _, error = await _run_module("frames", gen, semaphore=asyncio.Semaphore(1),
        constraints=artifact["constraints"], knowledge_graph={"sources": sources})
    assert error is not None
    assert output["teaching_plan"]["facts"] == artifact["teaching_plan"]["facts"]
    assert all(not frame["visual_objects"] for frame in output["frames"])
    with pytest.raises(ValueError):
        ensure_exportable(output)


@pytest.mark.asyncio
async def test_real_supported_visual_but_missing_component_reports_fact_gap():
    import asyncio
    from pathlib import Path
    from types import SimpleNamespace

    from services.module_dispatcher import _run_module

    path = Path(__file__).parents[1] / "evals/datasets/teaching_material_intent_scope_retest_20261030/candidate/dev_bubble_recursive_scope.json"
    artifact = json.loads(path.read_text(encoding="utf-8"))["artifact"]
    assert artifact["visual_evidence_audit"]["status"] == "advisory_supported"
    assert artifact["citation_audit"]["missing_component_ids"] == ["g2.c1"]
    generator = SimpleNamespace(generate=AsyncMock(return_value=artifact), validate=lambda _value: [])
    _, output, _, error = await _run_module("frames", generator, semaphore=asyncio.Semaphore(1),
        constraints=artifact["constraints"], knowledge_graph=artifact["knowledge_graph"])
    assert error == "教学事实尚未完整交付，已保留诊断，视频依赖已阻止"
    assert output["visual_evidence_audit"] == artifact["visual_evidence_audit"]
    with pytest.raises(ValueError):
        ensure_exportable(output)


def binding_repair_fixture():
    # Minimal reproduction of the Ruby input/call/print binding failure;
    # model verdicts below are controlled transport tests, not entailment scores.
    artifact, _, sources, _ = fixture()
    sources[0]["content"] = "list = gets\nbubble_sort(list)\nprint list"
    sources[0]["locator"] = f"section:1;char:0-{len(sources[0]['content'])}"
    artifact["topic"] = "按源码说明输入读取、调用与打印顺序"
    artifact["knowledge_graph"]["sources"] = deepcopy(sources)
    pack = build_pack([{"statement": text, "premises": [], "goal_ids": ["g1"],
                       "evidence_refs": [{"tag": "E1", "quote": quote}]}
                      for text, quote in [("源码先调用 bubble_sort(list)，再 print list", "bubble_sort(list)\nprint list"),
                                          ("源码用 gets 读取输入并赋给 list", "list = gets")]], sources,
                      {"objectives": [artifact["topic"]]})
    artifact["frames"][0]["fact_ids"] = [pack["facts"][0]["fact_id"]]
    artifact["frames"][0]["visual_objects"] = [{"id": "steps", "type": "table", "headers": ["语句"],
                                                "rows": [["list = gets"], ["bubble_sort(list)"], ["print list"]]}]
    artifact["frames"][0]["interaction_hooks"] = [{"type": "button", "param": "reveal", "label": "显示原文"}]
    return apply_pack(artifact, pack, sources), pack, sources


@pytest.mark.asyncio
@pytest.mark.parametrize("final", ["supported", "unsupported", "budget_exceeded"])
async def test_existing_fact_binding_repair_preserves_interaction_and_requires_fresh_review(final):
    artifact, pack, sources = binding_repair_fixture()
    original = deepcopy(artifact)
    inputs = []
    def model_call(**kwargs):
        inputs.append(json.loads(kwargs["user_message"]))
        if len(inputs) == 2 and final == "budget_exceeded":
            raise ModelBudgetExceeded("synthetic budget stop")
        value = response(kwargs, "unsupported" if len(inputs) == 1 else final)
        if len(inputs) == 1:
            value["reviews"][0]["suggested_fact_ids"] = [pack["facts"][1]["fact_id"]]
        return value
    model = AsyncMock(side_effect=model_call)
    checked = await review_visuals_once(artifact, pack, sources, llm_call=model, allow_source_repair=True)
    assert artifact == original and model.await_count == 2
    assert checked["visual_evidence_audit"]["repair"]["strategy"] == "fact_binding"
    assert inputs[1]["frames"][0]["fact_ids"] == [f["fact_id"] for f in pack["facts"]]
    for key in ("visual_objects", "state_snapshot", "interaction_hooks", "animations"):
        assert inputs[0]["frames"][0][key] == inputs[1]["frames"][0][key]
    if final == "supported":
        assert checked["frames"][0]["interaction_hooks"] == original["frames"][0]["interaction_hooks"]
        ensure_exportable(checked)
    else:
        with pytest.raises(ValueError):
            ensure_exportable(checked)


@pytest.mark.asyncio
@pytest.mark.parametrize("suggestions", [["foreign_fact"], [123], ["duplicate", "duplicate"]])
async def test_invalid_binding_suggestions_never_receive_a_second_review(suggestions):
    artifact, pack, sources = binding_repair_fixture()
    def model_call(**kwargs):
        value = response(kwargs, "unsupported")
        value["reviews"][0]["suggested_fact_ids"] = suggestions
        return value
    model = AsyncMock(side_effect=model_call)
    checked = await review_visuals_once(artifact, pack, sources, llm_call=model, allow_source_repair=True)
    assert model.await_count == 1
    assert checked["visual_evidence_audit"]["status"] == "unavailable"
    with pytest.raises(ValueError):
        ensure_exportable(checked)


@pytest.mark.asyncio
async def test_redundant_suggestion_does_not_open_static_repair_or_reset_budget():
    artifact, pack, sources = source_repair_fixture()
    def call(**kwargs):
        result = response(kwargs, "unsupported")
        result["reviews"][0]["suggested_fact_ids"] = artifact["frames"][0]["fact_ids"]
        return result
    model = AsyncMock(side_effect=call)
    checked = await review_visuals_once(artifact, pack, sources, llm_call=model, allow_source_repair=True)
    assert model.await_count == 1
    assert checked["visual_evidence_audit"]["repair_skip_reason"] == "no_new_fact_binding"
    with pytest.raises(ValueError):
        ensure_exportable(checked)


@pytest.mark.asyncio
async def test_fact_binding_cannot_exceed_eight_selected_facts():
    artifact, _, sources, plan = fixture()
    pack = build_pack([{"statement": f"Synthetic fact {chr(97 + i)}", "premises": [], "goal_ids": ["g1"],
        "evidence_refs": [{"tag": "E1", "quote": sources[0]["content"]}]} for i in range(9)], sources, plan)
    artifact["frames"][0]["fact_ids"] = [f["fact_id"] for f in pack["facts"][:8]]
    artifact = apply_pack(artifact, pack, sources)
    def call(**kwargs):
        result = response(kwargs, "unsupported")
        result["reviews"][0]["suggested_fact_ids"] = [pack["facts"][8]["fact_id"]]
        return result
    model = AsyncMock(side_effect=call)
    checked = await review_visuals_once(artifact, pack, sources, llm_call=model, allow_source_repair=True)
    assert model.await_count == 1
    assert checked["visual_evidence_audit"]["repair_skip_reason"] == "fact_selection_limit"
