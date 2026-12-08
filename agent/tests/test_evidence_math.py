import pytest

from services.evidence_math import normalize_loop_ranges
from services.query_plan import build_query_plan
from services.teaching_evidence import build_pack, validate_pack

CODE = "void sort(int[] A) { for (int i=0; i<A.length-1; i++) { compare(A, i); } }"


def sources(code=CODE):
    return [{"source_id": "lecture", "chunk_id": "c", "version": "v3", "locator": "section:1;char:0-100",
             "content_kind": "code", "content": code}]


def fact(statement):
    return {"statement": statement, "premises": [], "goal_ids": ["g1"], "component_ids": ["g1.c1"],
            "evidence_refs": [{"tag": "E1", "quote": CODE}]}


def plan():
    return {"query_plan": build_query_plan([{"description": "解释循环边界", "kind": "material", "requirements": ["循环边界"],
            "premises": [], "queries": ["loop bound"]}], "问题")}


def test_inclusive_integer_array_bound_is_equivalent_but_not_semantic_certificate():
    normalized, notes = normalize_loop_ranges("外层 i 从 0 到 A.length-2。", sources(), CODE)
    assert normalized == "外层 i 从 0 且 i < A.length-1。"
    assert notes and not notes[0]["semantic_entailment_verified"]
    pack = build_pack([fact("外层 i 从 0 到 A.length-2。")], sources(), plan())
    assert pack["facts"] and pack["facts"][0]["evidence_transformations"]
    assert validate_pack(pack, sources())["facts"] == pack["facts"]


@pytest.mark.parametrize("statement", ["外层 i 从 0 到 A.length-3。", "外层 i 从 1 到 A.length-2。",
                                       "外层 j 从 0 到 A.length-2。", "外层 i 从 0 到 B.length-2。",
                                       "外层 i 从 0 到 A.length-1（即 n-2）。"])
def test_wrong_bounds_variables_and_contradictory_claims_are_not_normalized(statement):
    normalized, notes = normalize_loop_ranges(statement, sources(), CODE)
    assert normalized == statement and not notes
    assert not build_pack([fact(statement)], sources(), plan())["facts"]


@pytest.mark.parametrize("code", [CODE.replace("compare(A, i);", "i += 2;"),
                                  CODE.replace("compare(A, i);", "break;"), CODE[:-1],
                                  CODE.replace("compare(A, i);", "A = new int[1];"),
                                  CODE.replace("compare(A, i);", "mutate(ref i);"),
                                  "// " + CODE, 'String text = "' + CODE + '";',
                                  CODE.replace("A.length", "bound").replace("int[] A", "double bound")])
def test_mutation_early_exit_partial_fake_or_nonintegral_loop_is_unproved(code):
    claim = "i 从 0 到 A.length-2。" if "A.length" in code else "i 从 0 到 bound-1。"
    assert normalize_loop_ranges(claim, sources(code), code) == (claim, [])


def test_header_must_be_in_the_actual_quotes_and_unrelated_numbers_stay_checked():
    claim = "i 从 0 到 A.length-2。"
    assert normalize_loop_ranges(claim, sources(), "compare(A,i);") == (claim, [])
    assert normalize_loop_ranges(claim, sources(), "for (int i=0; i<A.length-1; i++) {}") == (claim, [])
    pack = build_pack([fact(claim + "并访问7个顶点。")], sources(), plan())
    assert not pack["facts"]


def test_v1_historical_guard_is_unchanged():
    old_fact = fact("i 从 0 到 A.length-2。")
    old_fact.pop("component_ids")
    assert not build_pack([old_fact], sources(), {"objectives": ["循环边界"]})["facts"]
