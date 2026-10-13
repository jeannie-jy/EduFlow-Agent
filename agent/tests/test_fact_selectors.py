from copy import deepcopy

import pytest

from services.evidence_revision import raw_facts_for_catalog
from services.fact_selectors import FactSelectorRequest
from services.query_plan import build_query_plan
from services.teaching_evidence import build_pack, fact_schema, validate_pack


def setup(text):
    sources = [{"source_id": "course", "chunk_id": "chunk", "version": "v3", "locator": "section:1;char:0-900",
                "title": "course", "content_kind": "formula", "content": text}]
    plan = {"query_plan": build_query_plan([{"description": "解释公式", "kind": "material", "requirements": ["公式"],
            "premises": [], "queries": ["formula"]}], "解释公式")}
    request = FactSelectorRequest({"properties": {"teaching_facts": fact_schema(components=True)}, "required": ["teaching_facts"]}, sources)
    return sources, plan, request


def response(request, choice=1):
    return {"evidence_scope": request.scope, "teaching_facts": [{"statement": "资料中的公式表达式", "premises": [],
        "goal_ids": ["g1"], "component_ids": ["g1.c1"], "evidence_refs": [{"tag": "E1", "choice": choice}]}]}


def test_json_escapes_are_restored_without_model_transcription():
    text = r'{"formula":"\\frac{n(n-1)}{2}"}'
    sources, plan, request = setup(text)
    resolved = request.resolve(response(request), sources)
    pack = build_pack(resolved["teaching_facts"], sources, plan)
    assert pack["facts"][0]["evidence_refs"][0]["quote"] == text
    assert not pack["semantic_entailment_verified"]
    schema = request.schema["properties"]["teaching_facts"]["items"]["properties"]["evidence_refs"]["items"]
    assert set(schema["properties"]) == {"tag", "choice"}


def test_repeated_literal_uses_selected_offset_and_survives_catalog_rebinding():
    sources, plan, request = setup("abcdefghij" * 90)
    raw = request.resolve(response(request, 2), sources)["teaching_facts"]
    pack = build_pack(raw, sources, plan)
    assert pack["facts"][0]["evidence_refs"][0]["start"] == 300
    assert validate_pack(pack, sources)["facts"] == pack["facts"]
    rebound = build_pack(raw_facts_for_catalog(pack, sources), sources, plan)
    assert pack["facts"][0]["fact_id"] == rebound["facts"][0]["fact_id"]


def test_request_nonce_and_catalog_version_both_bound():
    sources, _, request = setup("A literal source formula.")
    bad = response(request)
    bad["evidence_scope"] = "old-response"
    with pytest.raises(ValueError, match="stale"):
        request.resolve(bad, sources)
    changed = deepcopy(sources)
    changed[0]["version"] = "old-version"
    with pytest.raises(ValueError, match="stale"):
        request.resolve(response(request), changed)


def test_repair_schema_replaces_previous_scope_and_missing_scope_still_fails_closed():
    sources, _, request = setup("A literal source formula.")
    repair = FactSelectorRequest(request.schema, sources)
    assert next(iter(repair.schema["properties"])) == "evidence_scope"
    assert repair.schema["required"][0] == "evidence_scope"
    assert repair.schema["required"].count("evidence_scope") == 1
    assert repair.schema["properties"]["evidence_scope"]["enum"] == [repair.scope]
    assert repair.scope != request.scope
    for invalid in (response(request), {"teaching_facts": response(repair)["teaching_facts"]}):
        with pytest.raises(ValueError, match="stale"):
            repair.resolve(invalid, sources)


@pytest.mark.parametrize("choice", [0, 999, True, "1"])
def test_invalid_selector_retains_missing_targets(choice):
    sources, plan, request = setup("A literal source formula.")
    pack = build_pack(request.resolve(response(request, choice), sources)["teaching_facts"], sources, plan)
    assert not pack["facts"] and pack["missing_component_ids"] == ["g1.c1"]


def test_mixed_quote_and_selector_is_rejected_and_short_typed_formula_supported():
    sources, plan, request = setup("O(n)")
    assert build_pack(request.resolve(response(request), sources)["teaching_facts"], sources, plan)["facts"]
    bad = response(request)
    bad["teaching_facts"][0]["evidence_refs"][0]["quote"] = "O(n)"
    assert not build_pack(request.resolve(bad, sources)["teaching_facts"], sources, plan)["facts"]
