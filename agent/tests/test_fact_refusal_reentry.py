import pytest

from agents.nodes import _apply_material_citation_gate
from services.material_citations import citation_refusal


def test_canonical_refusal_removes_rejected_root_facts_and_survives_second_gate():
    stale = {"schema_version": "teaching_evidence_v2", "catalog_binding": "obsolete", "facts": [{"statement": "rejected"}]}
    draft = {"teaching_evidence_pack": stale, "teaching_plan": {"status": "complete"},
             "knowledge_graph": {"sources": [{"content": "rejected"}]}, "frames": [{"narration": "rejected"}]}
    refusal = citation_refusal(draft, [], ["citation_unverified"])
    assert "teaching_evidence_pack" not in refusal
    assert refusal["teaching_plan"]["status"] == "incomplete"
    state = {"constraints": {"knowledge_scope": "selected_materials"}, "retrieval": {"sources": []},
             "knowledge_graph": {"teaching_evidence_pack": stale}}
    checked = _apply_material_citation_gate(refusal, state, render=True)
    assert checked == refusal
    assert checked["frames"][0]["state_snapshot"]["evidence_status"] == "citation_unverified"
    assert checked["knowledge_graph"]["sources"] == []
    assert draft["teaching_evidence_pack"] == stale


def test_unmarked_stale_pack_is_still_rejected_not_silently_accepted():
    state = {"constraints": {"knowledge_scope": "selected_materials"}, "retrieval": {"sources": []}}
    with pytest.raises(ValueError, match="stale_evidence_catalog"):
        _apply_material_citation_gate({"teaching_evidence_pack": {
            "schema_version": "teaching_evidence_v2", "catalog_binding": "obsolete"}}, state)
