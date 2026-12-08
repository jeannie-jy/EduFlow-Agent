import json
from pathlib import Path

import pytest

from evals.acceptance_bundle import load_bundle
from evals.runners.teaching_rag_v2 import preflight
from services.teaching_evidence import digest


@pytest.mark.parametrize("version", ["20261027", "20261028", "20261028_trial"])
def test_committed_acceptance_sources_ranges_and_receipt_are_unchanged(version):
    datasets = Path(__file__).resolve().parents[1] / "evals/datasets"
    frozen = datasets / f"teaching_independent_{version}"
    manifest = json.loads((frozen / "manifest.json").read_text(encoding="utf-8"))
    receipt = json.loads((frozen / "preparation-receipt.json").read_text(encoding="utf-8"))
    docs, _ = load_bundle(manifest, datasets / "teaching_independent_candidates_20261013")
    assert docs == json.loads((frozen / "documents.json").read_text(encoding="utf-8"))
    result = preflight(manifest, docs)
    assert result["passed"] and result["distinct_gold_fact_count"] == 101
    assert digest(manifest) == receipt["manifest_sha256"]
    assert receipt["provider_calls"] == 0 and receipt["quality_acceptance_passed"] is False
    assert len({case["boundary_category"] for case in manifest["cases"] if case["kind"] == "boundary"}) == 10


def test_retry_fix_refreeze_changes_code_binding_without_changing_cases_or_sources():
    datasets = Path(__file__).resolve().parents[1] / "evals/datasets"
    old, new = [json.loads((datasets / f"teaching_independent_{version}" / "manifest.json").read_text(encoding="utf-8"))
                for version in ("20261027", "20261028")]
    assert old["cases"] == new["cases"]
    assert old["sources"] == new["sources"]
    assert old["model_config_sha256"] == new["model_config_sha256"]
    assert old["baseline_revision"] != new["baseline_revision"]
    assert new["baseline_revision"] == new["candidate_revision"]
    assert new["frozen_at"] == "2026-10-28"


def test_hard_cap_trial_preserves_all_cases_sources_and_model_binding():
    datasets = Path(__file__).resolve().parents[1] / "evals/datasets"
    old, trial = [json.loads((datasets / f"teaching_independent_{version}" / "manifest.json").read_text(encoding="utf-8"))
                  for version in ("20261028", "20261028_trial")]
    for field in ("cases", "sources", "model_config_sha256", "evaluation_profile"):
        assert old[field] == trial[field]
    assert trial["baseline_revision"] == trial["candidate_revision"] == "5ea21a6ed3ae26017ecd3aeaeb29e628f7d7ec42"
