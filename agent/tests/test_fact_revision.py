from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from services.evidence_review import apply_advisory_review, review_input
from services.fact_revision import revise_facts_bounded
from services.model_budget import ModelBudgetExceeded
from services.query_plan import build_query_plan
from services.teaching_evidence import build_pack, ensure_exportable, partial_pack_dsl


@pytest.fixture
def fixture():
    topic = "解释Dijkstra的机制和前提"
    plan = {"query_plan": build_query_plan([{"description": topic, "kind": "material",
        "requirements": ["松弛更新暂定距离", "选取暂定距离最小的未定顶点"], "premises": ["非负边权"],
        "queries": ["Dijkstra relaxation", "Dijkstra non-negative edge weights"]}], topic)}
    content = ["Relaxation updates the tentative distance.", "Dijkstra requires non-negative edge weights.",
               "Choose the unsettled vertex with the smallest tentative distance."]
    sources = [{"source_id": "course", "chunk_id": f"c{i}", "version": "v3", "title": "lecture",
        "locator": f"page:{i+1};char:0-100", "content_kind": "paragraph", "content": text} for i, text in enumerate(content)]
    initial = [{"statement": "松弛更新暂定距离", "premises": [], "goal_ids": ["g1"], "component_ids": ["g1.c1"],
                "evidence_refs": [{"tag": "E1", "quote": content[0]}]}]
    return topic, plan, sources, initial


async def supported(pack, _sources):
    return {"reviews": [{"fact_id": fact["fact_id"], "verdict": "supported", **{key: "supported" for key in ("scope_verdict", "conditions_verdict", "conflict_verdict")}, "supported_component_ids": fact["component_ids"],
                         "reason": "Synthetic review fixture, not acceptance proof."} for fact in pack["facts"]]}


@pytest.mark.asyncio
async def test_repair_does_not_re_review_reworded_covered_components(fixture):
    topic, plan, sources, initial = fixture
    duplicate = {**initial[0], "statement": "松弛会更新暂定距离"}
    review = AsyncMock(side_effect=supported)
    pack, result = await revise_facts_bounded(
        topic, plan, {"sources": sources}, initial, retrieve=AsyncMock(),
        repair=AsyncMock(return_value=[duplicate]), review=review, retrieval_limit=0,
    )
    assert review.await_count == 1
    assert len(pack["facts"]) == 1
    assert result["fact_revision"]["stop_reason"] == "no_new_valid_facts"
    assert pack["missing_component_ids"] == ["g1.c2", "g1.p1"]


def test_real_recursive_scan_feedback_identifies_unmatched_formula_without_accepting_it():
    import json
    from copy import deepcopy
    from pathlib import Path

    from services.fact_revision import _repair_feedback

    path = Path(__file__).parents[1] / "evals/datasets/teaching_material_intent_scope_retest_20261030/candidate/dev_bubble_recursive_scope.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    raw = record["retrieval"]["fact_revision"]["drafts"][0]["raw_facts"]
    original = deepcopy(raw)
    index = next(i for i, row in enumerate(raw) if "n-2" in row.get("statement", ""))
    pack = {"catalog_binding": "synthetic-current", "facts": []}
    feedback = _repair_feedback({**pack, "issues": [f"fact_{index}:unsupported_numbers_formula_or_premise"]}, raw, [], pack)
    assert feedback["rejected_candidates"][0]["unmatched_index_formulas"] == ["n-2"]
    assert feedback["use"] == "diagnostics_only_not_accepted_facts"
    assert raw == original and pack["facts"] == []
    assert "evidence_refs" not in str(feedback) and "E6" not in str(feedback)


@pytest.mark.asyncio
async def test_single_repair_receives_rejection_reason_without_stale_tags_or_automatic_acceptance(fixture):
    from copy import deepcopy

    topic, plan, sources, initial = fixture
    rejected = deepcopy(initial)
    rejected[0]["statement"] = "松弛更新17次暂定距离"
    original = deepcopy(rejected)
    draft = build_pack(rejected, sources, plan)
    assert draft["issues"] == ["fact_0:unsupported_numbers_formula_or_premise"]
    async def repair(pack, catalog):
        feedback = pack["repair_feedback"]
        assert feedback["use"] == "diagnostics_only_not_accepted_facts"
        assert feedback["rejected_candidates"] == [{"statement": original[0]["statement"],
            "reason_code": "unsupported_numbers_formula_or_premise", "origin": "structural_validation"}]
        assert "E1" not in str(feedback)
        assert pack["facts"] == []  # Rejected diagnostics never become accepted facts.
        return initial + additions(catalog)
    callback, review = AsyncMock(side_effect=repair), AsyncMock(side_effect=supported)
    pack, result = await revise_facts_bounded(topic, plan, {"sources": sources}, rejected,
        retrieve=AsyncMock(return_value={"status": "ok", "sources": sources}), repair=callback, review=review)
    assert callback.await_count == 1 and review.await_count == 1
    assert rejected == original and "repair_feedback" not in pack
    assert not pack["missing_component_ids"]
    assert result["fact_revision"]["repair_feedback"]["rejected_candidates"]


@pytest.mark.asyncio
async def test_advisory_rejection_feedback_survives_catalog_reorder_and_still_needs_new_review(fixture):
    from copy import deepcopy

    topic, plan, sources, initial = fixture
    calls = 0
    async def review(pack, catalog):
        nonlocal calls
        calls += 1
        response = await supported(pack, catalog)
        if calls == 1:
            response["reviews"][0].update(verdict="unsupported", conditions_verdict="unsupported", reason="Missing source condition")
        return response
    async def repair(pack, catalog):
        feedback = pack["repair_feedback"]
        assert feedback["initial_catalog_binding"] != feedback["current_catalog_binding"]
        assert feedback["rejected_candidates"] == [{"statement": initial[0]["statement"],
            "reason_code": "advisory_review_rejected", "reason": "Missing source condition", "origin": "advisory_review"}]
        assert "evidence_refs" not in str(feedback)
        corrected = deepcopy(initial)
        position = next(index for index, source in enumerate(catalog, 1) if source["chunk_id"] == "c0")
        corrected[0]["evidence_refs"][0]["tag"] = f"E{position}"
        return corrected + additions(catalog)
    pack, result = await revise_facts_bounded(topic, plan, {"sources": sources}, initial,
        retrieve=AsyncMock(return_value={"status": "ok", "sources": list(reversed(sources))}),
        repair=repair, review=review)
    assert calls == 2 and not pack["missing_component_ids"]
    assert result["fact_revision"]["repair_attempts"] == 1
    assert "repair_feedback" not in pack


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["scope_verdict", "conditions_verdict", "conflict_verdict"])
async def test_any_failed_source_check_vetoes_overall_supported_and_retains_gap(fixture, key):
    _, plan, sources, initial = fixture
    pack = build_pack(initial, sources, plan)
    response = await supported(pack, sources)
    response["reviews"][0][key] = "uncertain"
    filtered, receipt = apply_advisory_review(pack, sources, response, plan)
    assert not filtered["facts"] and "g1.c1" in filtered["missing_component_ids"]
    assert receipt["reviews"][0][key] == "uncertain"
    payload = review_input(pack, sources)
    assert payload["spans"][0]["quote"] == initial[0]["evidence_refs"][0]["quote"]
    assert len(payload["contradiction_context"]) == 3
    assert all(c["use"] == "contradiction_detection_only" for c in payload["contradiction_context"])


def additions(sources):
    positions = {row["chunk_id"]: i for i, row in enumerate(sources, 1)}
    return [{"statement": "Dijkstra要求非负边权", "premises": ["非负边权"], "goal_ids": ["g1"], "component_ids": ["g1.p1"],
             "evidence_refs": [{"tag": f"E{positions['c1']}", "quote": next(row["content"] for row in sources if row["chunk_id"] == "c1")}]},
            {"statement": "选取暂定距离最小的未定顶点", "premises": [], "goal_ids": ["g1"], "component_ids": ["g1.c2"],
             "evidence_refs": [{"tag": f"E{positions['c2']}", "quote": next(row["content"] for row in sources if row["chunk_id"] == "c2")}]}]


@pytest.mark.asyncio
async def test_two_retrievals_one_additive_repair_keep_initial_fact_and_full_requirements(fixture):
    topic, plan, sources, initial = fixture
    retrieve = AsyncMock(side_effect=[{"status": "ok", "sources": [sources[1]], "trace": {"round": 1}},
                                     {"status": "ok", "sources": [sources[2]], "trace": {"round": 2}}])
    async def repaired(pack, catalog):
        assert pack["missing_component_ids"] == ["g1.c2", "g1.p1"]
        return additions(catalog)
    repair, review = AsyncMock(side_effect=repaired), AsyncMock(side_effect=supported)
    original = build_pack(initial, sources[:1], plan)
    pack, result = await revise_facts_bounded(topic, plan, {"sources": sources[:1]}, initial,
                                             retrieve=retrieve, repair=repair, review=review)
    assert retrieve.await_count == 2 and repair.await_count == 1 and review.await_count == 2
    assert not pack["missing_component_ids"] and len(pack["facts"]) == 3
    assert original["facts"][0]["fact_id"] in {fact["fact_id"] for fact in pack["facts"]}
    assert pack["goals"] == original["goals"] and not pack["semantic_entailment_verified"]
    assert result["fact_revision"]["retrieval_attempts"] == 2
    assert result["trace"]["expanded_context"][0]["chunk_id"] == "c0"
    assert {row["chunk_id"] for row in result["sources"]} == {"c0", "c1", "c2"}


@pytest.mark.asyncio
async def test_repeated_evidence_stops_search_but_allows_one_omission_repair(fixture):
    topic, plan, sources, initial = fixture
    retrieve = AsyncMock(return_value={"status": "ok", "sources": sources})
    repair = AsyncMock(side_effect=lambda pack, catalog: additions(catalog))
    pack, result = await revise_facts_bounded(topic, plan, {"sources": sources}, initial,
        retrieve=retrieve, repair=repair, review=supported)
    assert retrieve.await_count == 1 and repair.await_count == 1
    assert result["fact_revision"]["retrieval_stop_reason"] == "no_new_evidence"
    assert not pack["missing_goal_ids"]


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["initial_review", "retrieval", "repair"])
async def test_budget_stop_preserves_evidence_and_never_attempts_later_model_work(fixture, stage):
    topic, plan, sources, initial = fixture
    retrieve = AsyncMock(return_value={"status": "ok", "sources": sources})
    repair = AsyncMock(return_value=[])
    review = AsyncMock(side_effect=supported)
    if stage == "initial_review":
        review.side_effect = ModelBudgetExceeded("synthetic budget")
    elif stage == "retrieval":
        retrieve.return_value = {"status": "budget_exceeded", "sources": []}
    else:
        repair.side_effect = ModelBudgetExceeded("synthetic budget")
    pack, result = await revise_facts_bounded(topic, plan, {"sources": sources}, initial,
        retrieve=retrieve, repair=repair, review=review)
    assert result["fact_revision"]["stop_reason"] == "budget_exceeded"
    if stage != "repair":
        repair.assert_not_awaited()
    if stage == "initial_review":
        retrieve.assert_not_awaited()
        assert result["fact_revision"]["drafts"][0]["pack"]["facts"]
    else:
        assert pack["facts"][0]["base_statement"] == "松弛更新暂定距离"
    assert pack["missing_goal_ids"] == ["g1"]
    with pytest.raises(ValueError):
        ensure_exportable(partial_pack_dsl(pack, result["sources"], topic=topic, project_id="test", reason="budget_exceeded"))


def test_advisory_review_cannot_reassign_an_unrelated_fact_or_claim_release_proof(fixture):
    _, plan, sources, initial = fixture
    pack = build_pack(initial, sources, plan)
    fid = pack["facts"][0]["fact_id"]
    response = {"reviews": [{"fact_id": fid, "verdict": "supported", **{key: "supported" for key in ("scope_verdict", "conditions_verdict", "conflict_verdict")}, "supported_component_ids": ["g1.p1"], "reason": "unbound"}]}
    with pytest.raises(ValueError):
        apply_advisory_review(pack, sources, response, plan)
    response["reviews"][0]["supported_component_ids"] = []
    filtered, receipt = apply_advisory_review(pack, sources, response, plan)
    assert not filtered["facts"] and receipt["release_authority"] is False
    assert receipt["semantic_entailment_verified"] is False
    assert len(review_input(pack)["spans"]) == 1


def test_review_binds_each_fact_to_its_actual_question_not_just_a_component_number(fixture):
    _, plan, sources, initial = fixture
    pack = build_pack(initial, sources, plan)
    payload = review_input(pack)
    assert payload["facts"][0]["component_targets"] == [plan["query_plan"]["goals"][0]["components"][0]]
    assert payload["facts"][0]["component_targets"][0]["description"] == "松弛更新暂定距离"
    assert all(target["component_id"] in fact["component_ids"]
               for fact in payload["facts"] for target in fact["component_targets"])


@pytest.mark.asyncio
async def test_repair_can_recover_independent_statement_without_claiming_missing_premise(fixture):
    topic, plan, sources, initial = fixture
    # A real failure pattern: the operation is supported, but an appended
    # condition is not. Component support must not salvage that whole sentence.
    conditional = {**initial[0], "premises": ["所有边严格为正"],
                   "component_ids": ["g1.c1", "g1.p1"]}
    draft = build_pack([conditional], sources, plan)
    assert draft["facts"]
    response = {"reviews": [{"fact_id": draft["facts"][0]["fact_id"],
        "verdict": "unsupported", **{key: "supported" for key in ("scope_verdict", "conditions_verdict", "conflict_verdict")}, "supported_component_ids": ["g1.c1"],
        "reason": "操作有摘录支持，但附加条件缺证。"}]}
    filtered, _ = apply_advisory_review(draft, sources, response, plan)
    assert not filtered["facts"]

    retrieve = AsyncMock(return_value={"status": "ok", "sources": sources})
    repair = AsyncMock(return_value=initial)
    review = AsyncMock(side_effect=[response, await supported(build_pack(initial, sources, plan), sources)])
    pack, result = await revise_facts_bounded(topic, plan, {"sources": sources}, [conditional],
        retrieve=retrieve, repair=repair, review=review)
    assert pack["facts"][0]["statement"] == initial[0]["statement"]
    assert pack["facts"][0]["premises"] == []
    assert pack["missing_component_ids"] == ["g1.c2", "g1.p1"]
    assert pack["query_plan"] == plan["query_plan"]
    assert result["fact_revision"]["repair_attempts"] == 1
    assert result["fact_revision"]["drafts"][0]["raw_facts"] == [conditional]
    assert result["fact_revision"]["reviews"][0]["reviews"] == response["reviews"]
    with pytest.raises(ValueError):
        ensure_exportable(partial_pack_dsl(pack, sources, topic=topic, project_id="test", reason="missing_components"))


@pytest.mark.asyncio
async def test_outage_and_failed_repair_cannot_erase_accepted_facts(fixture):
    topic, plan, sources, initial = fixture
    for status in ("unavailable", "ok"):
        retrieve = AsyncMock(return_value={"status": status, "sources": sources, "error_type": "ConnectionError"})
        repair = AsyncMock(side_effect=RuntimeError("must not appear in trace"))
        pack, result = await revise_facts_bounded(topic, plan, {"sources": sources}, initial,
            retrieve=retrieve, repair=repair, review=supported)
        assert pack["facts"] and pack["missing_goal_ids"] == ["g1"]
        assert "must not appear" not in str(result["fact_revision"])
        if status == "unavailable":
            repair.assert_not_awaited()


@pytest.mark.asyncio
async def test_context_limit_preserves_accepted_fact_and_reports_remaining_targets(fixture):
    topic, plan, sources, initial = fixture
    retrieve = AsyncMock(return_value={"status": "ok", "sources": sources[1:]})
    repair = AsyncMock(return_value=[])
    with patch("services.fact_revision.get_settings", return_value=SimpleNamespace(retrieval_context_max_chars=1)):
        pack, result = await revise_facts_bounded(topic, plan, {"sources": sources[:1]}, initial,
            retrieve=retrieve, repair=repair, review=supported)
    assert pack["facts"] and result["fact_revision"]["stop_reason"] == "protected_context_exceeds_budget"
    repair.assert_not_awaited()


@pytest.mark.asyncio
async def test_focused_repair_has_room_when_old_accepted_excerpt_fills_context(fixture):
    topic, plan, sources, initial = fixture
    limit = max(len(row["content"]) for row in sources)
    sources[0]["content"] += " " * (limit - len(sources[0]["content"]))
    async def repair(pack, catalog):
        assert all(row in catalog for row in sources)
        return additions(catalog)
    with patch("services.fact_revision.get_settings", return_value=SimpleNamespace(retrieval_context_max_chars=limit * 2)):
        pack, result = await revise_facts_bounded(topic, plan, {"sources": sources[:1]}, initial,
            retrieve=AsyncMock(return_value={"status": "ok", "sources": sources[1:]}),
            repair=repair, review=supported)
    assert not pack["missing_component_ids"]
    assert len(pack["facts"]) == 3
    assert sum(len(row["content"]) for row in result["sources"]) <= limit * 4


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["unavailable", "budget_exceeded"])
async def test_unified_repair_keeps_failure_status_with_existing_sources(fixture, status):
    topic, plan, sources, initial = fixture
    pack, result = await revise_facts_bounded(topic, plan,
        {"status": "ok", "sources": sources[:1]}, initial,
        retrieve=AsyncMock(return_value={"status": status, "sources": []}),
        repair=AsyncMock(return_value=[]), review=supported, preserve_failure_status=True)
    assert result["status"] == status
    assert pack["facts"]


@pytest.mark.asyncio
@pytest.mark.parametrize("unified", [True])
async def test_main_node_uses_components_and_bounded_review_repair_without_legacy_fallback(fixture, monkeypatch, unified):
    import json

    from agents.nodes import knowledge_node
    from config import get_settings

    topic, plan, sources, initial = fixture
    sources[0]["metadata"] = {"diagnostic": "RANKING_METADATA_SENTINEL" * 300}
    monkeypatch.setattr(get_settings(), "teaching_evidence_enabled", False)
    retrieve = AsyncMock(side_effect=[{"status": "ok", "sources": sources[:1]},
                                     {"status": "ok", "sources": sources[1:]}])
    calls = []
    async def model(**kwargs):
        calls.append(kwargs)
        assert kwargs["max_attempts"] == (2 if len(calls) == 3 else 1)
        if "reviews" in kwargs["output_schema"]["properties"]:
            payload = json.loads(kwargs["user_message"].split("\n", 1)[1])
            return {"reviews": [{"fact_id": fact["fact_id"], "verdict": "supported",
                **{key: "supported" for key in ("scope_verdict", "conditions_verdict", "conflict_verdict")}, "supported_component_ids": fact["component_ids"], "reason": "synthetic mock"} for fact in payload["facts"]]}
        if len(calls) == 1:
            return {"concepts": [{"id": "unsafe", "name": "未审核概念", "type": "definition"}],
                    "edges": [], "key_terms": [], "evidence_scope": kwargs["output_schema"]["properties"]["evidence_scope"]["enum"][0],
                    "teaching_facts": [{**initial[0], "evidence_refs": [{"tag": "E1", "choice": 1}]}]}
        return {"concepts": [], "edges": [], "key_terms": [],
                "evidence_scope": kwargs["output_schema"]["properties"]["evidence_scope"]["enum"][0],
                "teaching_facts": [{**fact, "evidence_refs": [{"tag": fact["evidence_refs"][0]["tag"], "choice": 1}]}
                                   for fact in additions(sources)]}
    # Return all evidence on the first retry, then repeat it on the second.
    retrieve.side_effect = [{"status": "ok", "sources": sources[:1]},
                            {"status": "ok", "sources": sources[1:]},
                            {"status": "ok", "sources": sources[1:]}]
    with (
        patch("services.agentic_retrieval.retrieve_agentic_context", retrieve),
        patch("services.retrieval.retrieve_knowledge_context", new=AsyncMock(side_effect=AssertionError("legacy bypass"))),
        patch("agents.nodes.call_llm_structured", new=AsyncMock(side_effect=model)),
        patch("services.evidence_workflow.resolve_project_owner", new=AsyncMock(return_value="00000000-0000-0000-0000-000000000002")),
    ):
        result = await knowledge_node({"user_input": topic, "teaching_plan": plan,
            "constraints": {"knowledge_scope": "selected_materials"},
            "actor_id": "00000000-0000-0000-0000-000000000002" if unified else "owner",
            "project_id": "00000000-0000-0000-0000-000000000001" if unified else "project"})
    assert len(calls) == 4 and retrieve.await_count == 3
    first = calls[0]
    assert "RANKING_METADATA_SENTINEL" not in first["user_message"]
    assert sources[0]["content"] in first["user_message"]
    assert set(first["output_schema"]["properties"]) == {"teaching_facts", "evidence_scope"}
    pack = result["teaching_evidence_pack"]
    assert pack["schema_version"] == "teaching_evidence_v2" and not pack["missing_goal_ids"]
    assert result["knowledge_graph"]["sources"] == result["retrieval"]["sources"]
    assert all(item["name"] != "未审核概念" for item in result["knowledge_graph"]["concepts"])
    assert result["retrieval"]["fact_revision"]["repair_attempts"] == 1


@pytest.mark.asyncio
async def test_budget_partial_blocks_coder_module_and_quality_model_calls(fixture):
    from agents.nodes import generate_frames_dsl, quality_node
    from generators.frames_generator import FramesGenerator

    topic, plan, sources, initial = fixture
    pack = build_pack(initial, sources, plan)
    knowledge = {"sources": sources, "teaching_evidence_pack": pack, "generation_stop_reason": "budget_exceeded"}
    state = {"user_input": topic, "teaching_plan": plan, "knowledge_graph": knowledge,
             "constraints": {"knowledge_scope": "selected_materials"}, "retrieval": {"sources": sources}, "project_id": "project"}
    with patch("agents.nodes.call_llm_structured", new=AsyncMock(side_effect=AssertionError("billing after budget stop"))) as calls:
        coded = await generate_frames_dsl(state)
        quality = await quality_node({**state, "dsl": coded["dsl"]})
    calls.assert_not_awaited()
    assert coded["dsl"]["frames"] and quality["quality_report"]["is_blocking"]
    assert quality["quality_report"]["scores"]["completeness"] == 0
    with patch("agents.llm_client.call_llm_structured", new=AsyncMock(side_effect=AssertionError("module billing after stop"))) as calls:
        module = await FramesGenerator().generate(teaching_plan=plan, knowledge_graph=knowledge, user_input=topic,
            constraints=state["constraints"], project_id="project")
    calls.assert_not_awaited()
    assert module["frames"] and module["citation_audit"]["status"] == "incomplete"
    with pytest.raises(ValueError):
        ensure_exportable(module)
