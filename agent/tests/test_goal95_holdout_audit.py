"""The independent benchmark cannot pass by dropping facts or inventing pages."""

import hashlib
import json
from copy import deepcopy

import pytest
from pypdf import PdfWriter

from evals.runners.audit_goal95_holdout import (
    audit,
    audit_partial,
    clauses,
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
