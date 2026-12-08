from copy import deepcopy

import pytest

from services.material_citations import citation_catalog_binding
from services.query_plan import build_query_plan
from services.teaching_evidence import apply_pack, build_pack, ensure_exportable, validate_pack
from services.web_retrieval import snapshot_sources


def fixture():
    text = "Breadth-first search uses a first-in first-out queue to process vertices in discovery order."
    sources = snapshot_sources({"url": "https://example.edu/bfs", "raw_content": text}, "2026-10-27T00:00:00+00:00")
    plan = {"query_plan": build_query_plan([{"description": "BFS队列", "kind": "material", "requirements": ["说明FIFO"],
        "premises": [], "queries": ["BFS FIFO"]}], "解释BFS")}
    facts = [{"statement": "BFS使用先进先出队列。", "premises": [], "goal_ids": ["g1"], "component_ids": ["g1.c1"],
              "evidence_refs": [{"tag": "E1", "quote": text}]}]
    return plan, sources, facts


def test_web_pack_rechecks_snapshot_and_carries_link_through_export():
    plan, sources, facts = fixture()
    pack = build_pack(facts, sources, plan)
    assert not pack["issues"] and pack["schema_version"] == "teaching_evidence_v3"
    assert pack["facts"][0]["provenance_type"] == "web"
    assert validate_pack(pack, sources) == pack
    dsl = apply_pack({"constraints": {"knowledge_scope": "open"}, "knowledge_graph": {"sources": sources},
        "frames": [{"frame_id": "f1", "fact_ids": [pack["facts"][0]["fact_id"]]}]}, pack, sources)
    ensure_exportable(dsl)
    ref = dsl["frames"][0]["sentence_citation_refs"][0]["evidence_refs"][0]
    assert ref["source_url"] == sources[0]["source_url"] and ref["web_snapshot"]["chunk_sha256"]


def test_web_section_number_cannot_be_claimed_as_a_course_page():
    plan, sources, facts = fixture()
    facts[0]["statement"] = "第1页说明BFS使用先进先出队列。"
    pack = build_pack(facts, sources, plan)
    assert not pack["facts"] and any("web_snapshot_is_not_page_location" in issue for issue in pack["issues"])


@pytest.mark.parametrize("field", ["source_url", "fetched_at", "content", "locator"])
def test_changed_url_snapshot_or_body_cannot_reuse_old_pack(field):
    plan, sources, facts = fixture()
    pack = build_pack(facts, sources, plan)
    changed = deepcopy(sources)
    if field == "fetched_at":
        changed[0]["web_snapshot"][field] = "2026-10-28T00:00:00+00:00"
    else:
        changed[0][field] += "changed"
    assert citation_catalog_binding(changed) != citation_catalog_binding(sources)
    with pytest.raises(ValueError):
        validate_pack(pack, changed)


def test_conflicting_component_stays_missing_even_with_supported_fact():
    plan, sources, facts = fixture()
    plan["conflicting_component_ids"] = ["g1.c1"]
    pack = build_pack(facts, sources, plan)
    assert pack["facts"] and pack["missing_component_ids"] == ["g1.c1"]
    assert validate_pack(pack, sources) == pack
    dsl = apply_pack({"knowledge_graph": {"sources": sources}, "frames": [
        {"frame_id": "f1", "fact_ids": [pack["facts"][0]["fact_id"]]}]}, pack, sources)
    assert dsl["citation_audit"]["status"] == "incomplete"
    with pytest.raises(ValueError):
        ensure_exportable(dsl)
