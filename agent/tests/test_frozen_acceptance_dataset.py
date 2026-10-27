import json
from pathlib import Path

from evals.acceptance_bundle import load_bundle
from evals.runners.teaching_rag_v2 import preflight
from services.teaching_evidence import digest


def test_committed_acceptance_sources_ranges_and_receipt_are_unchanged():
    datasets = Path(__file__).resolve().parents[1] / "evals/datasets"
    frozen = datasets / "teaching_independent_20261027"
    manifest = json.loads((frozen / "manifest.json").read_text(encoding="utf-8"))
    receipt = json.loads((frozen / "preparation-receipt.json").read_text(encoding="utf-8"))
    docs, _ = load_bundle(manifest, datasets / "teaching_independent_candidates_20261013")
    assert docs == json.loads((frozen / "documents.json").read_text(encoding="utf-8"))
    result = preflight(manifest, docs)
    assert result["passed"] and result["distinct_gold_fact_count"] == 101
    assert digest(manifest) == receipt["manifest_sha256"]
    assert receipt["provider_calls"] == 0 and receipt["quality_acceptance_passed"] is False
    assert len({case["boundary_category"] for case in manifest["cases"] if case["kind"] == "boundary"}) == 10
