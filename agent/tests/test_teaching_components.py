from copy import deepcopy

import pytest

from services.evidence_revision import merge_evidence_catalog, raw_facts_for_catalog
from services.query_plan import build_query_plan, gap_query_plan
from services.teaching_evidence import (
    COMPONENT_POLICY,
    apply_pack,
    build_pack,
    complete_fact_selection,
    ensure_exportable,
    validate_pack,
)


@pytest.fixture
def sources():
    return [{"source_id": "course", "chunk_id": "c1", "version": "v3", "title": "lecture",
             "locator": "page:1;char:0-100", "content_kind": "paragraph",
             "content": "Dijkstra requires non-negative edge weights."},
            {"source_id": "course", "chunk_id": "c2", "version": "v3", "title": "lecture",
             "locator": "page:2;char:0-100", "content_kind": "paragraph",
             "content": "Relaxation updates the tentative distance."}]


@pytest.fixture
def plan():
    return {"query_plan": build_query_plan([{"description": "解释Dijkstra前提与松弛", "kind": "material",
        "requirements": ["松弛更新暂定距离"], "premises": ["非负边权前提"],
        "queries": ["Dijkstra relaxation", "Dijkstra non-negative weights"]}], "用户需求")}


def raw(sources, *, premise=False):
    return {"statement": "Dijkstra要求非负边权" if premise else "松弛更新暂定距离",
            "premises": ["非负边权"] if premise else [], "goal_ids": ["g1"],
            "component_ids": ["g1.p1"] if premise else ["g1.c1"],
            "evidence_refs": [{"tag": "E1" if premise else "E2", "quote": sources[0 if premise else 1]["content"]}]}


def dsl(pack, sources):
    return {"constraints": {"knowledge_scope": "selected_materials"}, "knowledge_graph": {"sources": sources},
            "frames": [{"frame_id": "f1", "fact_ids": [pack["facts"][0]["fact_id"]], "visual_objects": []}]}


def test_binding_g1_does_not_cover_its_unanswered_premise(sources, plan):
    pack = build_pack([raw(sources)], sources, plan)
    assert pack["schema_version"] == COMPONENT_POLICY
    assert pack["missing_goal_ids"] == ["g1"] and pack["missing_component_ids"] == ["g1.p1"]
    checked = apply_pack(dsl(pack, sources), pack, sources)
    assert checked["frames"] and checked["citation_audit"]["status"] == "incomplete"
    with pytest.raises(ValueError):
        ensure_exportable(checked)


def test_selection_delivers_every_available_component_without_inventing_missing_facts(sources, plan):
    pack = build_pack([raw(sources), raw(sources, premise=True)], sources, plan)
    selected = complete_fact_selection(dsl(pack, sources), pack)
    assert len(selected["frames"][0]["fact_ids"]) == 1
    assert len(selected["frames"]) == 2
    assert selected["frames"][1]["visual_objects"][0]["rows"] == [[pack["facts"][1]["statement"]]]
    checked = apply_pack(selected, pack, sources)
    assert not checked["citation_audit"]["missing_component_ids"]
    assert checked["citation_audit"]["semantic_entailment_verified"] is False
    assert checked["teaching_plan"]["coverage_basis"] == "component_bindings_not_entailment"
    assert checked["citation_policy_version"] == COMPONENT_POLICY
    ensure_exportable(checked)


@pytest.mark.parametrize("change", ["missing_component", "unknown_component", "wrong_goal", "fake_coverage", "metadata"])
def test_invalid_component_or_evidence_cannot_become_complete(sources, plan, change):
    fact = raw(sources)
    if change == "missing_component":
        fact.pop("component_ids")
    elif change == "unknown_component":
        fact["component_ids"] = ["g1.c100"]
    elif change == "wrong_goal":
        fact["goal_ids"] = ["g2"]
    elif change == "metadata":
        sources[1]["content_kind"] = "metadata"
    pack = build_pack([fact], sources, plan)
    if change == "fake_coverage":
        pack["missing_component_ids"] = []
        with pytest.raises(ValueError):
            validate_pack(pack, sources)
    else:
        assert not pack["facts"] and pack["missing_goal_ids"] == ["g1"]


def test_evidence_compaction_rebinds_e_tags_without_changing_accepted_fact_identity(sources, plan):
    pack = build_pack([raw(sources)], sources, plan)
    new = {**sources[0], "chunk_id": "new", "locator": "page:3;char:0-100", "content": "An additional full source statement."}
    merged, trace = merge_evidence_catalog(pack, sources, [new], max_chars=100)
    assert sources[1] in merged and new in merged and sources[0] not in merged
    rebuilt = build_pack(raw_facts_for_catalog(pack, merged), merged, plan)
    assert rebuilt["facts"][0]["fact_id"] == pack["facts"][0]["fact_id"]
    assert rebuilt["facts"][0]["evidence_refs"][0]["tag"] == "E1"
    assert trace["new_evidence_count"] == 1 and trace["excluded_sources"]
    with pytest.raises(ValueError, match="changed"):
        merge_evidence_catalog(pack, sources, [{**sources[1], "content": "changed"}], max_chars=100)


def test_context_budget_never_deletes_protected_facts_to_fake_completeness(sources, plan):
    pack = build_pack([raw(sources)], sources, plan)
    merged, trace = merge_evidence_catalog(pack, sources, [], max_chars=1)
    assert merged == sources and trace["status"] == "protected_context_exceeds_budget"
    assert pack["missing_goal_ids"] == ["g1"]


def test_gap_queries_preserve_all_original_requirements_and_goal_identities(plan):
    original = deepcopy(plan["query_plan"])
    refined, focus = gap_query_plan(original, "用户需求", ["g1.p1"], round_no=1)
    assert focus == ["g1"] and refined["goals"][0]["queries"][0] == "非负边权前提"
    assert refined["goals"][0]["components"] == original["goals"][0]["components"]
    assert original == plan["query_plan"]
    with pytest.raises(ValueError):
        gap_query_plan(original, "用户需求", ["g1.p1"], round_no=3)


def test_short_typed_formula_can_be_quoted_in_full_but_arbitrary_substrings_cannot():
    plan = {"query_plan": build_query_plan([{"description": "说明复杂度公式", "kind": "material",
        "requirements": ["复杂度公式"], "premises": [], "queries": ["complexity formula"]}], "问题")}
    source = {"source_id": "formula-source", "chunk_id": "f1", "version": "v3", "title": "公式",
              "locator": "page:1;char:0-6", "content_kind": "formula", "content": "O(V+E)"}
    fact = {"statement": "运行时间为O(V+E)", "premises": [], "goal_ids": ["g1"], "component_ids": ["g1.c1"],
            "evidence_refs": [{"tag": "E1", "quote": "O(V+E)"}]}
    pack = build_pack([fact], [source], plan)
    assert pack["facts"] and not pack["missing_component_ids"]
    assert not pack["semantic_entailment_verified"]
    source["content"] += " is only one part of the explanation."
    assert not build_pack([fact], [source], plan)["facts"]
