import hashlib
import importlib.util
import json
from pathlib import Path

from evals.acceptance_bundle import case_constraints, load_bundle
from evals.graders.evidence_spans import validate_gold
from services.teaching_evidence import digest

BASE = Path(__file__).resolve().parents[1] / "evals/datasets/teaching_independent_candidates_20261028"


def prepared_module():
    spec = importlib.util.spec_from_file_location("fresh_acceptance_prepare", BASE / "preparation/freeze_acceptance.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_fresh_raw_sources_and_reviewed_facts_are_bound_and_not_historical():
    inventory = json.loads((BASE / "inventory.json").read_text(encoding="utf-8"))
    review = json.loads((BASE / "reviewed-facts.json").read_text(encoding="utf-8"))
    sources = inventory["sources"]
    assert len(sources) == 8
    assert len({source["collection_id"] for source in sources}) == 2
    assert not {source["sha256"] for source in sources} & set(inventory["exposure_history"]["history"])
    for source in sources:
        assert hashlib.sha256((BASE / source["path"]).read_bytes()).hexdigest() == source["sha256"]
        assert source["license_review_complete"] and source["model_processing_authorized"]
    module = prepared_module()
    manifest, docs, checked = module.assemble("a" * 40, "2026-10-28")
    assert load_bundle(manifest, BASE)[0] == docs
    assert checked["passed"] and checked["distinct_gold_fact_count"] == 102
    validate_gold(review["facts"], docs)
    assert not set(review["semantic_dedup_exclusions"]) & {fact["gold_fact_id"] for fact in review["facts"]}
    assert review["provider_calls"] == 0


def test_fresh_tasks_cover_all_facts_sources_and_distinct_boundaries_without_prompt_gold():
    manifest, _, _ = prepared_module().assemble("b" * 40, "2026-10-28")
    positives = [case for case in manifest["cases"] if case["kind"] == "positive"]
    boundaries = [case for case in manifest["cases"] if case["kind"] == "boundary"]
    assert len(positives) == 30 and len(boundaries) == 10
    assert len({case["boundary_category"] for case in boundaries}) == 10
    assert {sid for case in positives for sid in case["source_ids"]} == {source["source_id"] for source in manifest["sources"]}
    assert len({fact["gold_fact_id"] for case in positives for fact in case["required_facts"]}) == 102
    for case in manifest["cases"]:
        assert "required_facts" not in case_constraints(case)
    assert manifest["evaluation_profile"] == {"modules": ["frames"], "generation": "production_defaults", "network": False}


def test_frozen_fresh_manifest_and_development_suite_are_disjoint_and_unchanged():
    datasets = BASE.parent
    frozen = datasets / "teaching_independent_fresh_20261028"
    manifest = json.loads((frozen / "manifest.json").read_text(encoding="utf-8"))
    receipt = json.loads((frozen / "preparation-receipt.json").read_text(encoding="utf-8"))
    suite = json.loads((datasets / "teaching_development_retest_20261028/suite.json").read_text(encoding="utf-8"))
    expected, documents, checked = prepared_module().assemble(manifest["baseline_revision"], "2026-10-28")
    assert manifest == expected and checked["passed"]
    assert digest(manifest) == receipt["manifest_sha256"]
    assert receipt["provider_calls"] == 0 and receipt["quality_acceptance_passed"] is False
    assert documents == json.loads((frozen / "documents.json").read_text(encoding="utf-8"))
    assert not {source["sha256"] for source in suite["sources"]} & {source["sha256"] for source in manifest["sources"]}
    assert suite["revision"] == manifest["baseline_revision"] == manifest["candidate_revision"]
    assert suite["model_config_sha256"] == manifest["model_config_sha256"]
    assert suite["independent_acceptance"] is False
    assert all("required_facts" not in case for case in suite["cases"])
