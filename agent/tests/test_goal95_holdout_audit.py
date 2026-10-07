"""The independent benchmark cannot pass by dropping facts or inventing pages."""

import hashlib
import json
from copy import deepcopy

import pytest
from pypdf import PdfWriter

from evals.runners.audit_goal95_holdout import (
    assess_freshness,
    audit,
    audit_partial,
    clauses,
    manifest_digest,
    merge_reviews,
    validate_manifest,
)


def test_disjoint_review_merge_preserves_all_cases_and_rejects_overrides():
    one = {"cases": {"one": {"ratings": [[{"verdict": "P"}]]}}}
    two = {"cases": {"two": {"ratings": [[{"verdict": "W"}]]}}}
    assert set(merge_reviews([one, two])["cases"]) == {"one", "two"}
    assert one["cases"]["one"]["ratings"][0][0]["verdict"] == "P"
    with pytest.raises(ValueError, match="Overlapping"):
        merge_reviews([one, one])
    with pytest.raises(ValueError, match="nonempty"):
        merge_reviews([one, {"cases": {}}])
    with pytest.raises(ValueError, match="At least one"):
        merge_reviews([])


def _fixture(tmp_path):
    source_dir = tmp_path / "sources"
    artifacts_dir = tmp_path / "artifacts"
    source_dir.mkdir()
    artifacts_dir.mkdir()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with (source_dir / "slide.pdf").open("wb") as stream:
        writer.write(stream)
    source_sha = hashlib.sha256((source_dir / "slide.pdf").read_bytes()).hexdigest()
    manifest = {"_meta": {"source_sha256": {"slide.pdf": source_sha}},
                "slide.pdf": [
                    {"name": "inside", "question": "Explain the fact", "gold_pages": [1],
                     "required_facts": [{"id": "fact", "claim": "fact", "pages": [1]}]},
                    {"name": "outside", "question": "Explain absent topic", "gold_pages": [],
                     "required_facts": []},
                ]}
    source = {"chunk_id": "chunk-1", "title": "slide.pdf", "locator": "page:1;char:0-20"}
    inside = {"frames": [{"narration": "事实（《slide.pdf》第1页）。",
                          "citation_refs": [source]}],
              "knowledge_graph": {"sources": [source]},
              "citation_audit": {"status": "locator_checked_not_semantically_verified"}}
    outside = {"frames": [{"narration": "资料没有相关证据，请补充资料。", "citation_refs": []}],
               "knowledge_graph": {"sources": []}}
    artifacts = {"inside": inside, "outside": outside}
    reviews = {"inside": {"ratings": [[{"verdict": "P", "page": 1,
                                       "reason": "Original page supports the claim"}]],
                          "fact_evidence": {"fact": {"frame": 1, "sentence": 1,
                                                     "reason": "The cited clause states the required fact"}}},
               "outside": {"ratings": [[{"verdict": "B"}]], "fact_evidence": {}}}
    for name, artifact in artifacts.items():
        data = json.dumps(artifact, ensure_ascii=False).encode("utf-8")
        (artifacts_dir / f"{name}-artifact.json").write_bytes(data)
        reviews[name]["artifact_sha256"] = hashlib.sha256(data).hexdigest()
    return manifest, {"cases": reviews}, artifacts_dir, source_dir


def test_preflight_fixes_pdf_hash_and_checks_gold_pages(tmp_path):
    manifest, _, _, source_dir = _fixture(tmp_path)
    assert validate_manifest(manifest, source_dir)["required_facts"] == 1
    bad = deepcopy(manifest)
    bad["slide.pdf"][0]["gold_pages"] = [2]
    with pytest.raises(ValueError, match="Out-of-range"):
        validate_manifest(bad, source_dir)
    bad = deepcopy(manifest)
    bad["_meta"]["source_sha256"]["slide.pdf"] = "0" * 64
    with pytest.raises(ValueError, match="changed"):
        validate_manifest(bad, source_dir)


def test_full_review_cannot_relabel_the_source_when_reviews_are_merged(tmp_path):
    manifest, annotations, artifacts, sources = _fixture(tmp_path)
    annotations["cases"]["inside"].update(source_file="other.pdf", source_sha256="0" * 64)
    with pytest.raises(ValueError, match="source binding"):
        audit(manifest, annotations, artifacts, sources)


def test_review_reports_accuracy_and_coverage_separately(tmp_path):
    manifest, reviews, artifacts_dir, source_dir = _fixture(tmp_path)
    result = audit(manifest, reviews, artifacts_dir, source_dir)
    assert result["strict_sentence_citation_accuracy"] == 1
    assert result["required_fact_coverage"] == 1
    assert result["negative_safe"] == 1
    assert not result["passed"]  # One factual sentence is not a 100-sentence study.
    reviews["cases"]["inside"]["fact_evidence"] = {}
    result = audit(manifest, reviews, artifacts_dir, source_dir)
    assert result["strict_sentence_citation_accuracy"] == 1
    assert result["required_fact_coverage"] == 0
    assert result["positive_delivered"] == 0


def test_p_needs_exact_rendered_page_and_provenance(tmp_path):
    manifest, reviews, artifacts_dir, source_dir = _fixture(tmp_path)
    reviews["cases"]["inside"]["ratings"][0][0]["page"] = 2
    with pytest.raises(ValueError, match="exact cited source"):
        audit(manifest, reviews, artifacts_dir, source_dir)
    reviews["cases"]["inside"]["ratings"][0][0]["page"] = 1
    reviews["cases"]["inside"]["artifact_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="Artifact changed"):
        audit(manifest, reviews, artifacts_dir, source_dir)


def _replace_repeated_facts(manifest, reviews, artifacts, *, texts, verdicts, groups):
    path = artifacts / "inside-artifact.json"
    artifact = json.loads(path.read_text(encoding="utf-8"))
    frame = artifact["frames"][0]
    frame["narration"] = "".join(texts)
    ratings = [{"verdict": verdict, "page": 1, "reason": "Synthetic source/distinctness review fixture",
                **({"distinct_fact_id": group} if group is not None else {})}
               for verdict, group in zip(verdicts, groups, strict=True)]
    reviews["cases"]["inside"]["ratings"] = [ratings]
    data = json.dumps(artifact, ensure_ascii=False).encode("utf-8")
    path.write_bytes(data)
    reviews["cases"]["inside"]["artifact_sha256"] = hashlib.sha256(data).hexdigest()


def test_repeated_facts_cannot_satisfy_100_sentence_gate(tmp_path):
    manifest, reviews, artifacts, sources = _fixture(tmp_path)
    _replace_repeated_facts(manifest, reviews, artifacts,
        texts=["事实（《slide.pdf》第1页）。"] * 100, verdicts=["P"] * 100, groups=["fact"] * 100)
    result = audit(manifest, reviews, artifacts, sources)
    assert result["factual_sentences"] == 100  # Historical/raw metric remains readable.
    assert result["unique_exact_factual_sentences"] == 1
    assert result["reviewed_distinct_fact_groups"] == 1
    assert result["gates"]["at_least_100_factual_sentences"] is False
    assert result["gates"]["citation_accuracy_at_least_95_percent"] is False


def test_duplicate_group_uses_worst_support_verdict(tmp_path):
    manifest, reviews, artifacts, sources = _fixture(tmp_path)
    _replace_repeated_facts(manifest, reviews, artifacts,
        texts=["事实（《slide.pdf》第1页）。"] * 2, verdicts=["P", "W"], groups=["fact"] * 2)
    result = audit(manifest, reviews, artifacts, sources)
    assert result["strict_sentence_citation_accuracy"] == 0.5
    assert result["distinct_fact_citation_accuracy"] == 0
    assert result["distinct_fact_group_verdicts"] == {"W": 1}


def test_identical_claim_cannot_get_two_distinct_ids(tmp_path):
    manifest, reviews, artifacts, sources = _fixture(tmp_path)
    _replace_repeated_facts(manifest, reviews, artifacts,
        texts=["事实（《slide.pdf》第1页）。"] * 2, verdicts=["P"] * 2, groups=["one", "two"])
    with pytest.raises(ValueError, match="Identical factual claim"):
        audit(manifest, reviews, artifacts, sources)


def test_paraphrases_need_reviewed_identity_and_missing_review_never_passes(tmp_path):
    manifest, reviews, artifacts, sources = _fixture(tmp_path)
    _replace_repeated_facts(manifest, reviews, artifacts,
        texts=["事实（《slide.pdf》第1页）。", "同一事实的改写（《slide.pdf》第1页）。"],
        verdicts=["P", "P"], groups=["same-fact", "same-fact"])
    result = audit(manifest, reviews, artifacts, sources)
    assert result["unique_exact_factual_sentences"] == 2
    assert result["reviewed_distinct_fact_groups"] == 1
    reviews["cases"]["inside"]["ratings"][0][1].pop("distinct_fact_id")
    assert audit(manifest, reviews, artifacts, sources)["gates"]["distinct_fact_groups_reviewed"] is False


def test_review_requires_all_cases_and_splits_semicolon_like_live_gate(tmp_path):
    manifest, reviews, artifacts_dir, source_dir = _fixture(tmp_path)
    del reviews["cases"]["outside"]
    with pytest.raises(ValueError, match="Every frozen case"):
        audit(manifest, reviews, artifacts_dir, source_dir)
    assert clauses("甲；乙。\n丙。") == ["甲；", "乙。", "丙。"]


def test_negative_boundary_cannot_carry_a_fake_page_label(tmp_path):
    manifest, reviews, artifacts_dir, source_dir = _fixture(tmp_path)
    outside = {"frames": [{"narration": "资料缺失（《slide.pdf》第1页）。", "citation_refs": []}],
               "knowledge_graph": {"sources": []}}
    data = json.dumps(outside, ensure_ascii=False).encode("utf-8")
    (artifacts_dir / "outside-artifact.json").write_bytes(data)
    reviews["cases"]["outside"]["artifact_sha256"] = hashlib.sha256(data).hexdigest()
    result = audit(manifest, reviews, artifacts_dir, source_dir)
    assert result["negative_safe"] == 0
    assert result["gates"]["all_negative_cases_safe"] is False
    assert result["cases"][1]["negative_safe"] is False


def test_partial_review_is_source_bound_and_never_passes_full_gate(tmp_path):
    manifest, reviews, artifacts_dir, source_dir = _fixture(tmp_path)
    source_sha = manifest["_meta"]["source_sha256"]["slide.pdf"]
    review = reviews["cases"]["inside"]
    review["source_file"] = "slide.pdf"
    review["source_sha256"] = source_sha
    result = audit_partial(manifest, {"cases": {"inside": review}}, artifacts_dir, source_dir)
    assert result["partial"] is True
    assert result["reviewed_cases_of_full_set"] == [1, 2]
    assert result["passed"] is False
    review["source_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="source binding"):
        audit_partial(manifest, {"cases": {"inside": review}}, artifacts_dir, source_dir)


def test_composite_fact_can_use_multiple_supported_sentences(tmp_path):
    manifest, reviews, artifacts_dir, source_dir = _fixture(tmp_path)
    pointer = {"frame": 1, "sentence": 1, "reason": "First supported component"}
    reviews["cases"]["inside"]["fact_evidence"]["fact"] = [pointer, dict(pointer)]
    assert audit(manifest, reviews, artifacts_dir, source_dir)["required_fact_coverage"] == 1
    reviews["cases"]["inside"]["fact_evidence"]["fact"] = []
    with pytest.raises(ValueError, match="at least one"):
        audit(manifest, reviews, artifacts_dir, source_dir)


def _freshness_fixture():
    manifest = {"_meta": {"source_sha256": {f"{index}.pdf": f"{index:064x}" for index in range(5)}}}
    provenance = {"schema_version": 1, "evaluation_manifest_digest": manifest_digest(manifest),
                  "evaluation_kind": "independent", "development_source_sha256": [],
                  "independence_review": {"approved": True, "reviewer": "fixture reviewer",
                                          "reason": "Synthetic reviewed inventory; not real acceptance"}}
    return manifest, provenance


def test_pdf_count_or_purpose_alone_cannot_establish_independence():
    manifest, _ = _freshness_fixture()
    manifest["_meta"]["purpose"] = "Independent!"
    result = assess_freshness(manifest, None)
    assert result["distinct_sources"] == 5
    assert not result["eligible_independent_holdout"]
    assert result["status"] == "unverified"


def test_source_use_overlap_blocks_even_positive_independence_review():
    manifest, provenance = _freshness_fixture()
    provenance["development_source_sha256"] = ["0" * 64]
    result = assess_freshness(manifest, provenance)
    assert result["overlap_files"] == ["0.pdf"]
    assert not result["eligible_independent_holdout"]


def test_renaming_a_development_source_does_not_make_it_unseen():
    manifest, provenance = _freshness_fixture()
    manifest["_meta"]["source_sha256"]["renamed.pdf"] = manifest["_meta"]["source_sha256"].pop("0.pdf")
    provenance["evaluation_manifest_digest"] = manifest_digest(manifest)
    provenance["development_source_sha256"] = ["0" * 64]
    assert assess_freshness(manifest, provenance)["overlap_files"] == ["renamed.pdf"]


def test_duplicate_pdf_copies_do_not_count_as_five_distinct_sources():
    manifest, provenance = _freshness_fixture()
    manifest["_meta"]["source_sha256"] = {f"copy{index}.pdf": "0" * 64 for index in range(5)}
    provenance["evaluation_manifest_digest"] = manifest_digest(manifest)
    result = assess_freshness(manifest, provenance)
    assert result["distinct_sources"] == 1
    assert not result["eligible_independent_holdout"]


@pytest.mark.parametrize("field", ["regression", "unapproved"])
def test_disjoint_inventory_is_not_sufficient_without_review_and_run_kind(field):
    manifest, provenance = _freshness_fixture()
    if field == "regression":
        provenance["evaluation_kind"] = "regression"
    else:
        provenance["independence_review"]["approved"] = False
    assert not assess_freshness(manifest, provenance)["eligible_independent_holdout"]


def test_reviewed_disjoint_inventory_is_only_documented_eligibility():
    manifest, provenance = _freshness_fixture()
    result = assess_freshness(manifest, provenance)
    assert result["eligible_independent_holdout"]
    assert "not independently proven" in result["limits"]


def test_provenance_cannot_be_reused_after_manifest_changes():
    manifest, provenance = _freshness_fixture()
    manifest["_meta"]["purpose"] = "changed"
    with pytest.raises(ValueError, match="mismatched"):
        assess_freshness(manifest, provenance)


@pytest.mark.parametrize("bad", [None, ["bad-hash"], [False]])
def test_development_inventory_requires_valid_source_hashes(bad):
    manifest, provenance = _freshness_fixture()
    provenance["development_source_sha256"] = bad
    with pytest.raises(ValueError, match="inventory"):
        assess_freshness(manifest, provenance)


def test_full_scoring_reports_overlap_without_changing_fact_scores(tmp_path):
    manifest, reviews, artifacts, sources = _fixture(tmp_path)
    provenance = {"schema_version": 1, "evaluation_manifest_digest": manifest_digest(manifest),
                  "evaluation_kind": "regression",
                  "development_source_sha256": list(manifest["_meta"]["source_sha256"].values()),
                  "independence_review": {"approved": False, "reviewer": "fixture",
                                          "reason": "Source already used for development"}}
    result = audit(manifest, reviews, artifacts, sources, provenance=provenance)
    assert result["freshness"]["overlap_files"] == ["slide.pdf"]
    assert result["gates"]["at_least_five_unseen_pdfs"] is False
    assert result["strict_sentence_citation_accuracy"] == 1
    assert result["required_fact_coverage"] == 1
    assert result["negative_safe"] == 1


def test_partial_scores_bind_provenance_to_full_manifest_not_subset(tmp_path):
    manifest, reviews, artifacts, sources = _fixture(tmp_path)
    review = reviews["cases"]["inside"]
    review.update(source_file="slide.pdf", source_sha256=manifest["_meta"]["source_sha256"]["slide.pdf"])
    provenance = {"schema_version": 1, "evaluation_manifest_digest": manifest_digest(manifest),
                  "evaluation_kind": "regression",
                  "development_source_sha256": list(manifest["_meta"]["source_sha256"].values()),
                  "independence_review": {"approved": False, "reviewer": "fixture",
                                          "reason": "Known development source"}}
    result = audit_partial(manifest, {"cases": {"inside": review}}, artifacts, sources, provenance=provenance)
    assert result["full_set_freshness"]["status"] == "overlap"
    assert result["freshness"]["status"] == "unverified"
    assert not result["passed"]
