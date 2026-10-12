from copy import deepcopy

import pytest

from evals.graders.evidence_spans import PROTOCOL, diagnose, measure
from services.teaching_evidence import digest


def data():
    documents = {"a": {"sections": {"page:1": "prefix necessary premise suffix", "page:2": "nonnegative weights"}},
                 "b": {"sections": {"page:1": "prefix necessary premise suffix"}}}
    bindings = [{"source_id": key, "source_key": key, "version": "v1", "document_sha256": digest(doc)}
                for key, doc in documents.items()]
    facts = [{"gold_fact_id": "f1", "statement": "A necessary premise",
              "evidence_groups": [[{"source_id": "a", "locator": "page:1", "start": 7, "end": 24,
                                    "quote": "necessary premise"}]]}]
    return facts, documents, bindings


def chunk(source="a", page="page:1", start=7, end=24):
    _, documents, _ = data()
    return {"source_key": source, "version": "v1", "locator": f"{page};char:{start}-{end}",
            "content": documents[source]["sections"][page][start:end]}


def test_identical_page_and_text_from_different_source_cannot_hit():
    facts, documents, bindings = data()
    assert measure(facts, [chunk("b")], bindings, documents)["recall"] == 0
    assert measure(facts, [chunk()], bindings, documents)["recall"] == 1


def test_same_page_unrelated_text_and_partial_tail_do_not_hit():
    facts, documents, bindings = data()
    assert measure(facts, [chunk(start=0, end=6)], bindings, documents)["recall"] == 0
    assert measure(facts, [chunk(start=7, end=23)], bindings, documents)["recall"] == 0


def test_adjacent_ranges_cover_but_discontinuous_ranges_do_not():
    facts, documents, bindings = data()
    assert measure(facts, [chunk(start=7, end=16), chunk(start=16, end=24)], bindings, documents)["recall"] == 1
    assert measure(facts, [chunk(start=7, end=16), chunk(start=17, end=24)], bindings, documents)["recall"] == 0


def test_cross_page_joint_premise_and_equivalent_alternative():
    facts, documents, bindings = data()
    facts[0]["evidence_groups"][0].append({**facts[0]["evidence_groups"][0][0], "source_id": "b"})
    facts[0]["evidence_groups"].append([{"source_id": "a", "locator": "page:2", "start": 0, "end": 19,
                                          "quote": "nonnegative weights"}])
    assert measure(facts, [chunk("b")], bindings, documents)["recall"] == 0
    assert measure(facts, [chunk("b"), chunk(page="page:2", start=0, end=19)], bindings, documents)["recall"] == 1


@pytest.mark.parametrize("change", [{"version": "old"}, {"content": "invented"}, {"locator": "page:1"},
                                   {"locator": "page:1;char:7-999"}, {"source_key": "unknown"}])
def test_unbound_or_tampered_chunk_is_unknown_not_zero(change):
    facts, documents, bindings = data()
    assert measure(facts, [{**chunk(), **change}], bindings, documents)["recall"] is None


def test_changed_canonical_document_is_rejected():
    facts, documents, bindings = data()
    documents["b"]["sections"]["page:1"] += "changed"
    assert measure(facts, [chunk()], bindings, documents)["reason"] == "invalid_or_changed_source_binding"


def test_invalid_gold_fails_before_scoring():
    facts, documents, bindings = data()
    facts[0]["evidence_groups"][0][0]["quote"] = "invented"
    with pytest.raises(ValueError, match="gold_range_not_exact"):
        measure(facts, [], bindings, documents)


def test_empty_observed_vs_missing_stage():
    facts, documents, bindings = data()
    assert measure(facts, [], bindings, documents)["recall"] == 0
    assert measure(facts, None, bindings, documents)["recall"] is None


def test_final_expansion_and_successful_retry_cannot_raise_initial_top5():
    facts, documents, bindings = data()
    trace = {"case_ranking_protocol": PROTOCOL, "case_ranked_chunks": [chunk("b")] * 5 + [chunk()],
             "candidate_chunks": [chunk()], "initial_expanded_context": [], "expanded_context": [chunk()]}
    retry = {"round": 1, "focus_goal_ids": ["g1"], "trace": {"case_ranking_protocol": PROTOCOL,
             "case_ranked_chunks": [chunk()], "candidate_chunks": [chunk()], "expanded_context": [chunk()]}}
    result = diagnose(facts, {"trace": trace, "fact_revision": {"retrievals": [retry]}}, bindings, documents)
    assert result["stages"]["initial_top5"]["recall"] == 0
    assert result["stages"]["initial_context"]["recall"] == 0
    assert result["stages"]["final_context"]["recall"] == 1
    assert result["repair_rounds"][0]["top5"]["recall"] == 1
    assert not result["formal_acceptance_passed"]
    before = deepcopy(trace)
    del before["case_ranking_protocol"]
    assert diagnose(facts, {"trace": before}, bindings, documents)["stages"]["initial_top5"]["recall"] is None
