import json

import pytest

from evals.runners.teaching_rag_v2 import score
from scripts.review_teaching_acceptance import load_runs, review_forms
from services.teaching_evidence import digest
from tests.test_teaching_rag_v2 import fixture


def test_review_templates_never_auto_grade_claims_or_boundaries():
    manifest, docs, runs, _ = fixture()
    forms = review_forms(manifest, runs)
    assert len(forms) == 40
    assert forms["c0"]["facts"][0]["label"] == "pending"
    assert forms["c0"]["facts"][0]["distinct_fact_id"] is None
    assert forms["c30"]["boundary_supported"] is None
    result = score(manifest, runs, forms, docs)
    assert result["rag_quality_passed"] is False and result["semantic_review_complete"] is False


def test_runs_require_complete_manifest_and_unchanged_artifacts(tmp_path):
    manifest, _, runs, _ = fixture()
    report = {"manifest_sha256": digest(manifest), "independent_acceptance": True,
              "run_complete": True, "completed_cases": 40, "budget_stopped": False,
              "results": {cid: {"artifact_sha256": digest(run["artifact"])} for cid, run in runs.items()}}
    for cid, run in runs.items():
        (tmp_path / f"{cid}.json").write_text(json.dumps(run), encoding="utf-8")
    (tmp_path / "report.json").write_text(json.dumps(report), encoding="utf-8")
    assert load_runs(manifest, tmp_path) == runs
    changed = runs["c0"]
    changed["artifact"]["frames"] = []
    (tmp_path / "c0.json").write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="changed_case_artifact"):
        load_runs(manifest, tmp_path)


@pytest.mark.parametrize("change", [{"run_complete": False}, {"budget_stopped": True}, {"completed_cases": 39}])
def test_stopped_run_cannot_be_reviewed_as_complete_even_with_all_forty_results(tmp_path, change):
    manifest, _, runs, _ = fixture()
    report = {"manifest_sha256": digest(manifest), "independent_acceptance": True,
              "run_complete": True, "completed_cases": 40, "budget_stopped": False,
              "results": {cid: {} for cid in runs}, **change}
    (tmp_path / "report.json").write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="complete_run_required"):
        load_runs(manifest, tmp_path)
