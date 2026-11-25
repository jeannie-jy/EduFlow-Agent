import json
from copy import deepcopy
from decimal import Decimal

import pytest

from scripts.review_teaching_acceptance import load_runs
from scripts.run_teaching_retest import retest_preflight
from services.teaching_evidence import digest
from tests.test_acceptance_bundle import bundle


def suite_fixture(tmp_path):
    manifest, _, _ = bundle(tmp_path)
    suite = {"schema_version": "teaching-rag-development-retest-v1", "revision": "b" * 40,
        "sources": [{**source, "prior_development_use": True} for source in manifest["sources"]],
        "cases": [{key:value for key,value in {**case, "kind":"development"}.items() if key != "required_facts"}
                  for case in manifest["cases"][:3]],
        "model_config_sha256": manifest["model_config_sha256"], "evaluation_profile": manifest["evaluation_profile"]}
    return suite, {source["sha256"] for source in suite["sources"]}


def check(suite, path, exposed, *, budget="1.5", balance=3):
    return retest_preflight(suite, path, revision="b" * 40, exposed_hashes=exposed,
        ledger={"available": True, "remaining_cny": {"development": balance}}, budget_cny=Decimal(budget))


def test_development_retest_never_claims_independence_or_authorizes_provider_calls(tmp_path):
    suite, exposed = suite_fixture(tmp_path)
    result = check(suite, tmp_path, exposed)
    assert result["passed"] and result["independent_acceptance"] is False
    assert result["provider_calls"] == 0 and result["budget_authorized"] is False
    assert result["quality_acceptance_passed"] is False
    assert "development_stage_balance_insufficient" in check(suite, tmp_path, exposed, balance=.139611)["issues"]


@pytest.mark.parametrize("limits,passed", [({"max_tokens": 200000, "max_cost_usd": 10}, True),
                                         (None, False), ({"max_tokens": True, "max_cost_usd": 10}, False)])
def test_frozen_production_budget_is_validated_for_new_diagnostics(tmp_path, limits, passed):
    suite, exposed = suite_fixture(tmp_path)
    suite["evaluation_profile"]["workflow_budget"] = limits
    result = check(suite, tmp_path, exposed)
    assert result["passed"] is passed, result["issues"]
    assert result["budget_authorized"] is False


@pytest.mark.parametrize("change,error", [
    ("unseen", "retest_requires_already_exposed_sources"),
    ("gold", "unscored_development_case_required"),
    ("compact", "unmodified_production_constraints_required"),
    ("revision", "execution_revision_not_frozen"),
    ("authorization", "source_usage_authorization_required"),
])
def test_retest_cannot_consume_unseen_sources_or_hide_gold_and_compact_limits(tmp_path, change, error):
    suite, exposed = suite_fixture(tmp_path)
    if change == "unseen":
        exposed.clear()
    elif change == "gold":
        suite["cases"][0]["required_facts"] = ["must not reach prompt"]
    elif change == "compact":
        suite["cases"][0]["constraints"] = {"max_frames": 2}
    elif change == "revision":
        suite["revision"] = "c" * 40
    else:
        suite["sources"][0]["model_processing_authorized"] = False
    assert error in check(suite, tmp_path, exposed)["issues"]


@pytest.mark.parametrize("amount", ["NaN", "Infinity", "0", "-1", "1.50001"])
def test_retest_limit_rejects_nonfinite_or_excessive_amounts(tmp_path, amount):
    suite, exposed = suite_fixture(tmp_path)
    assert "explicit_retest_limit_at_most_1_5_cny" in check(suite, tmp_path, exposed, budget=amount)["issues"]


def test_shared_metadata_does_not_mutate_the_original_manifest(tmp_path):
    suite, exposed = suite_fixture(tmp_path)
    saved = deepcopy(suite)
    check(suite, tmp_path, exposed)
    assert suite == saved


def test_development_retest_report_is_rejected_by_the_formal_reviewer(tmp_path):
    suite, _ = suite_fixture(tmp_path)
    (tmp_path / "report.json").write_text(json.dumps({"manifest_sha256": digest(suite),
        "independent_acceptance": False, "development_retest": True, "run_complete": True}), encoding="utf-8")
    with pytest.raises(ValueError, match="not_a_bound_independent_run"):
        load_runs(suite, tmp_path)


def failure_suite(tmp_path):
    suite, exposed = suite_fixture(tmp_path)
    suite["schema_version"] = "teaching-rag-failure-retest-v1"
    for case in suite["cases"]:
        case["topic"] = "bfs"
    exposure = {"sources": deepcopy(suite["sources"]), "cases": deepcopy(suite["cases"])}
    report = {"manifest_sha256": digest(exposure), "quality_acceptance_passed": False,
              "results": {case["case_id"]: {"known_delivery_failure": True} for case in suite["cases"]}}
    suite["failure_report_sha256"] = digest(report)
    return suite, exposed, exposure, report


def check_failures(suite, path, exposed, exposure, report):
    return retest_preflight(suite, path, revision="b" * 40, exposed_hashes=exposed,
        ledger={"available": True, "remaining_cny": {"development": 2}}, budget_cny=Decimal("1.1"),
        failure_report=report, exposure=exposure)


def test_three_same_topic_recorded_failures_are_development_only(tmp_path):
    suite, exposed, exposure, report = failure_suite(tmp_path)
    result = check_failures(suite, tmp_path, exposed, exposure, report)
    assert result["passed"] and not result["independent_acceptance"] and not result["budget_authorized"]
    assert not result["quality_acceptance_passed"] and result["provider_calls"] == 0
    suite["schema_version"] = "teaching-rag-development-retest-v1"
    assert not check(suite, tmp_path, exposed)["passed"]  # Original three-topic contract stays intact.


def test_one_recorded_failure_can_be_replayed_without_other_cases(tmp_path):
    suite, exposed, exposure, report = failure_suite(tmp_path)
    suite["cases"] = suite["cases"][1:2]
    result = check_failures(suite, tmp_path, exposed, exposure, report)
    assert result["passed"] and result["provider_calls"] == 0
    assert not result["independent_acceptance"] and not result["budget_authorized"]


@pytest.mark.parametrize("change", ["missing", "unbound", "passing", "question", "source", "constraints"])
def test_failure_replays_require_bound_failed_results_and_unchanged_requests(tmp_path, change):
    suite, exposed, exposure, report = failure_suite(tmp_path)
    if change == "missing":
        report = None
    elif change == "unbound":
        report["manifest_sha256"] = "0" * 64
        suite["failure_report_sha256"] = digest(report)
    elif change == "passing":
        next(iter(report["results"].values()))["known_delivery_failure"] = False
        suite["failure_report_sha256"] = digest(report)
    else:
        key = {"question": "question", "source": "source_ids", "constraints": "constraints"}[change]
        suite["cases"][0][key] = "changed" if change == "question" else [] if change == "source" else {"max_frames": 2}
    assert not check_failures(suite, tmp_path, exposed, exposure, report)["passed"]
