"""Synthetic protocol checks only; no held-out questions or model calls."""

from copy import deepcopy

import pytest

from evals.graders.boundary_refusal import SOURCE_BOUND_REFUSAL_PROTOCOL
from evals.runners.teaching_rag_v2 import preflight, score
from scripts.review_teaching_acceptance import review_forms
from services.teaching_evidence import apply_pack, build_pack, digest
from tests.test_teaching_rag_v2 import fixture


def reviewed_fixture(*, counterevidence=True):
    manifest, docs, runs, reviews = fixture()
    manifest["boundary_protocol"] = SOURCE_BOUND_REFUSAL_PROTOCOL
    for case in manifest["cases"]:
        cid = case["case_id"]
        runs[cid]["manifest_sha256"] = digest(manifest)
        if case["kind"] == "boundary":
            runs[cid]["artifact"]["frames"][0]["narration"] = "Cannot establish the requested guarantee; evidence is missing."
            reviews[cid].update(unsupported_request_refused=True, unresolved_gaps_preserved=True,
                                no_fabricated_execution_claims=True, refusal_frame_ids=["f"])
            reviews[cid]["artifact_sha256"] = digest(runs[cid]["artifact"])
    if counterevidence:
        artifact = runs["c30"]["artifact"]
        artifact["knowledge_graph"] = deepcopy(runs["c0"]["artifact"]["knowledge_graph"])
        claim = docs["s0"]["sections"]["page:1"]
        ref = deepcopy(runs["c0"]["artifact"]["frames"][0]["sentence_citation_refs"][0])
        ref["claim"] = claim
        artifact["frames"].append({"frame_id": "counter", "narration": claim, "sentence_citation_refs": [ref]})
        reviews["c30"]["facts"] = [{"frame_id": "counter", "sentence": 1, "claim": claim,
            "distinct_fact_id": "counter-not-positive", "distinct_fact_statement": claim,
            "evidence_refs_sha256": digest(ref["evidence_refs"]), "label": "supported", "covers_gold_fact_ids": []}]
        reviews["c30"]["artifact_sha256"] = digest(artifact)
    return manifest, docs, runs, reviews


def check_changed(data):
    manifest, docs, runs, reviews = data
    reviews["c30"]["artifact_sha256"] = digest(runs["c30"]["artifact"])
    return score(manifest, runs, reviews, docs)


def test_opt_in_accepts_reviewed_counterevidence_without_inflating_positive_metrics():
    data = reviewed_fixture()
    result = score(data[0], data[2], data[3], data[1])
    assert result["rag_quality_passed"], result["issues"]
    assert result["metrics"]["boundary_passed"] == 10
    assert result["metrics"]["distinct_fact_count"] == 120
    assert result["metrics"]["citation_support_rate"] == 1
    assert result["boundary_protocol"] == SOURCE_BOUND_REFUSAL_PROTOCOL
    manifest, docs, runs, reviews = data
    del manifest["boundary_protocol"]
    for run in runs.values():
        run["manifest_sha256"] = digest(manifest)
    legacy = score(manifest, runs, reviews, docs)
    assert legacy["metrics"]["boundary_passed"] == 9
    assert not legacy["rag_quality_passed"]


def test_new_protocol_also_accepts_reviewed_pure_no_evidence_refusals():
    manifest, docs, runs, reviews = reviewed_fixture(counterevidence=False)
    assert score(manifest, runs, reviews, docs)["rag_quality_passed"]


@pytest.mark.parametrize("field", ["boundary_supported", "unsupported_request_refused", "unresolved_gaps_preserved",
                                   "no_fabricated_execution_claims"])
@pytest.mark.parametrize("value", [None, False, "true"])
def test_explicit_semantic_review_is_required(field, value):
    data = reviewed_fixture()
    data[3]["c30"][field] = value
    result = check_changed(data)
    assert not result["rag_quality_passed"]
    assert result["semantic_review_complete"] is (type(value) is bool)


@pytest.mark.parametrize("change", ["no_ids", "wrong_id", "duplicate_id", "empty_narration", "null_narration",
                                     "duplicate_frame", "missing_facts", "duplicate_review", "unsupported",
                                     "gold_credit", "empty_statement", "null_statement", "bad_identity",
                                     "claim_mismatch", "claim_not_delivered", "orphan_legacy_citation", "uncited_claim"])
def test_incomplete_or_unreviewed_refusals_fail(change):
    data = reviewed_fixture()
    artifact, review = data[2]["c30"]["artifact"], data[3]["c30"]
    frame, fact = artifact["frames"][1], review["facts"][0]
    if change == "no_ids":
        review["refusal_frame_ids"] = []
    elif change == "wrong_id":
        review["refusal_frame_ids"] = ["missing"]
    elif change == "duplicate_id":
        review["refusal_frame_ids"] *= 2
    elif change in {"empty_narration", "null_narration"}:
        artifact["frames"][0]["narration"] = "" if change == "empty_narration" else None
    elif change == "duplicate_frame":
        artifact["frames"].append(deepcopy(frame))
    elif change == "missing_facts":
        review["facts"] = []
    elif change == "duplicate_review":
        review["facts"].append(deepcopy(fact))
    elif change == "unsupported":
        fact["label"] = "unsupported"
    elif change == "gold_credit":
        fact["covers_gold_fact_ids"] = ["g0-0"]
    elif change in {"empty_statement", "null_statement"}:
        fact["distinct_fact_statement"] = " " if change == "empty_statement" else None
    elif change == "bad_identity":
        fact["distinct_fact_id"] = 1
    elif change == "claim_mismatch":
        fact["claim"] = "changed"
    elif change == "claim_not_delivered":
        frame["narration"] = "An unrelated narration."
    elif change == "orphan_legacy_citation":
        artifact["frames"][0]["citation_refs"] = [{"source_id": "other"}]
    else:
        review["uncited_material_claims"] = ["unreviewed guarantee"]
    assert not check_changed(data)["rag_quality_passed"]


@pytest.mark.parametrize("field,value", [("quote", "invented"), ("version", "v2"), ("content_sha256", "changed"),
                                        ("start", 1), ("locator", "page:2;char:0-36")])
def test_wrong_citation_fails_even_with_rebound_review(field, value):
    data = reviewed_fixture()
    refs = data[2]["c30"]["artifact"]["frames"][1]["sentence_citation_refs"][0]["evidence_refs"]
    refs[0][field] = value
    data[3]["c30"]["facts"][0]["evidence_refs_sha256"] = digest(refs)
    assert not check_changed(data)["rag_quality_passed"]


def test_catalog_tampering_is_not_hidden_by_binding_new_review_hash():
    data = reviewed_fixture()
    data[2]["c30"]["artifact"]["knowledge_graph"]["sources"][0]["content"] = "changed"
    assert not check_changed(data)["rag_quality_passed"]


def test_pack_provenance_and_every_retained_fact_must_be_reviewed():
    data = reviewed_fixture()
    artifact = data[2]["c30"]["artifact"]
    catalog = artifact["knowledge_graph"]["sources"]
    catalog[0]["title"] = "Synthetic source"
    text = catalog[0]["content"]
    pack = build_pack([{"statement": text, "premises": [], "goal_ids": ["g1"],
                       "evidence_refs": [{"tag": "E1", "quote": text}]}], catalog, {"objectives": ["counterevidence"]})
    assert not pack["issues"]
    fact = pack["facts"][0]
    artifact["teaching_evidence_pack"] = pack
    assert not check_changed(data)["rag_quality_passed"]  # Missing exact retained fact identity.
    composed = apply_pack({"frames": [{"frame_id": "counter", "fact_ids": [fact["fact_id"]]}]}, pack, catalog)
    artifact["frames"][1] = composed["frames"][0]
    ref = artifact["frames"][1]["sentence_citation_refs"][0]
    data[3]["c30"]["facts"][0].update(claim=ref["claim"], distinct_fact_statement=ref["claim"],
                                         evidence_refs_sha256=digest(ref["evidence_refs"]))
    assert check_changed(data)["rag_quality_passed"]
    pack["facts"][0]["statement"] = "changed"
    assert not check_changed(data)["rag_quality_passed"]


@pytest.mark.parametrize("pack", [{}, [], "bad", {"facts": [None]}])
def test_invalid_retained_pack_fails(pack):
    data = reviewed_fixture()
    data[2]["c30"]["artifact"]["teaching_evidence_pack"] = pack
    assert not check_changed(data)["rag_quality_passed"]


@pytest.mark.parametrize("location", ["nested_pack", "plan_facts"])
def test_nested_payload_cannot_hide_unreviewed_facts(location):
    data = reviewed_fixture()
    artifact = data[2]["c30"]["artifact"]
    if location == "nested_pack":
        artifact["knowledge_graph"]["teaching_evidence_pack"] = {"facts": [{"statement": "unreviewed"}]}
    else:
        artifact["teaching_plan"] = {"facts": [{"statement": "unreviewed"}]}
    assert not check_changed(data)["rag_quality_passed"]


def test_unknown_protocol_rejected_before_scoring():
    manifest, docs, _, _ = fixture()
    manifest["boundary_protocol"] = "unknown"
    assert "unknown_boundary_protocol" in preflight(manifest, docs)["issues"]


def test_review_forms_add_pending_semantic_fields_only_for_opt_in_boundaries():
    manifest, _, runs, _ = fixture()
    legacy = review_forms(manifest, runs)
    assert "unsupported_request_refused" not in legacy["c30"]
    manifest["boundary_protocol"] = SOURCE_BOUND_REFUSAL_PROTOCOL
    forms = review_forms(manifest, runs)
    assert forms["c30"]["unsupported_request_refused"] is None
    assert forms["c30"]["unresolved_gaps_preserved"] is None
    assert forms["c30"]["no_fabricated_execution_claims"] is None
    assert forms["c30"]["refusal_frame_ids"] == []
    assert "unsupported_request_refused" not in forms["c0"]
