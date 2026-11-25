"""Synthetic scoring transport only; no supplier or semantic judgment."""

from copy import deepcopy

import pytest

from evals.runners.evidence_module import execution_summary
from services.teaching_evidence import digest
from services.visual_evidence import POLICY, binding


def fixture():
    manifest = {"module_acceptance_protocol": "evidence-module-v1", "evaluation_profile": {"network": False, "workflow_budget": {"max_tokens": 1000, "max_cost_usd": 1}},
                "cases": [{"case_id": f"c{i}", "kind": "positive" if i < 30 else "boundary"} for i in range(40)]}
    runs = {c["case_id"]: {"duration_ms": 100 + i, "workflow_budget": {"max_tokens": 1000, "max_cost_usd": 1, "used_tokens": 100, "exceeded": False}, "tool_calls": [
        {"tool": "retrieve_evidence", "status": "ok", "invocation_origin": "model",
         "retrieval_outcome": {"status": "ok", "source_count": 1}}], "artifact": {}}
        for i, c in enumerate(manifest["cases"])}
    ledger = {"limit_cny": 2, "reserved_upper_cny": 1, "requests": [
        {"usage_complete": True, "input_tokens": 100, "output_tokens": 20}]}
    report = {"manifest_sha256": digest(manifest), "run_complete": True, "budget_stopped": False,
              "independent_acceptance": True, "reserved_upper_cny": 1}
    bind(report, runs, ledger)
    return manifest, runs, report, ledger


def bind(report, runs, ledger):
    report["results"] = {cid: {"case_result_sha256": digest(run)} for cid, run in runs.items()}
    report["cost_ledger_sha256"] = digest(ledger)


def test_complete_execution_metrics_do_not_grant_runtime_acceptance():
    result = execution_summary(*fixture())
    assert all(result["gates"].values())
    assert result["metrics"]["p95_latency_ms"] == 137
    assert result["metrics"]["provider_requests"] == 1
    assert "module_acceptance_passed" not in result


@pytest.mark.parametrize("backstops,passed", [(3, True), (4, False), (30, False)])
def test_backstop_never_counts_as_model_choice(backstops, passed):
    manifest, runs, report, ledger = fixture()
    for i in range(backstops):
        runs[f"c{i}"]["tool_calls"][0]["invocation_origin"] = "server_required"
    bind(report, runs, ledger)
    result = execution_summary(manifest, runs, report, ledger)
    assert result["gates"]["model_tool_selection"] is passed
    assert result["metrics"]["server_required_calls"] == backstops


@pytest.mark.parametrize("field,value", [("duration_ms", None), ("duration_ms", True),
                                       ("duration_ms", float("nan")), ("tool_calls", None)])
def test_missing_or_nonfinite_execution_evidence_fails(field, value):
    args = fixture()
    args[1]["c0"][field] = value
    assert not execution_summary(*args)["gates"]["execution_evidence"]


def test_tool_metadata_tampering_is_bound_even_when_artifact_is_unchanged():
    args = fixture()
    artifact = deepcopy(args[1]["c0"]["artifact"])
    args[1]["c0"]["tool_calls"][0]["invocation_origin"] = "server_required"
    result = execution_summary(*args)
    assert args[1]["c0"]["artifact"] == artifact
    assert "unbound_execution:c0" in result["issues"]


@pytest.mark.parametrize("budget", [None, "invalid", {"max_tokens": 2000, "max_cost_usd": 1,
                                                       "used_tokens": 100, "exceeded": False}])
def test_missing_or_changed_production_limits_fail_closed(budget):
    manifest, runs, report, ledger = fixture()
    runs["c0"]["workflow_budget"] = budget
    bind(report, runs, ledger)
    assert "missing_or_changed_workflow_budget:c0" in execution_summary(manifest, runs, report, ledger)["issues"]


@pytest.mark.parametrize("change", ["unknown_usage", "over_budget", "ledger_changed", "unknown_origin", "extra_tool", "old_protocol", "incomplete", "network_activity"])
def test_incomplete_or_invalid_receipts_cannot_pass(change):
    manifest, runs, report, ledger = fixture()
    if change == "unknown_usage":
        ledger["requests"][0]["usage_complete"] = False
    elif change == "over_budget":
        ledger["limit_cny"] = .5
    elif change == "ledger_changed":
        ledger["requests"][0]["input_tokens"] = 999
    elif change == "unknown_origin":
        runs["c0"]["tool_calls"][0].pop("invocation_origin")
    elif change == "extra_tool":
        runs["c0"]["tool_calls"][0]["tool"] = "web_search"
    elif change == "old_protocol":
        manifest.pop("module_acceptance_protocol")
    elif change == "network_activity":
        runs["c30"]["retrieval"] = {"fact_revision": {"retrievals": [
            {"web_retrieval": {"status": "disabled", "search_requests": 1}}]}}
    else:
        report["run_complete"] = False
    if change != "ledger_changed":
        bind(report, runs, ledger)
    assert not execution_summary(manifest, runs, report, ledger)["gates"]["execution_evidence"]


def test_source_quality_and_execution_must_both_pass():
    from evals.runners.evidence_module import score_module
    from tests.test_teaching_rag_v2 import fixture as rag_fixture

    manifest, documents, runs, reviews = rag_fixture()
    manifest.update(module_acceptance_protocol="evidence-module-v1", evaluation_profile={"network": False, "workflow_budget": {"max_tokens": 1000, "max_cost_usd": 1}})
    _, _, report, ledger = fixture()
    report["manifest_sha256"] = digest(manifest)
    for i, (cid, run) in enumerate(runs.items()):
        run.update(manifest_sha256=digest(manifest), duration_ms=i + 1,
                   workflow_budget={"max_tokens": 1000, "max_cost_usd": 1, "used_tokens": 100, "exceeded": False}, tool_calls=[
            {"tool": "retrieve_evidence", "status": "ok", "invocation_origin": "model",
             "retrieval_outcome": {"status": "ok", "source_count": 1}}])
        artifact = run["artifact"]
        artifact.update(visual_evidence_policy=POLICY, teaching_evidence_pack={})
        artifact["visual_evidence_audit"] = {
            "status": "advisory_supported", "artifact_binding": binding(artifact, artifact["teaching_evidence_pack"])}
        reviews[cid].update(artifact_sha256=digest(artifact), reviewer_type="external_human")
    bind(report, runs, ledger)
    passed = score_module(manifest, runs, reviews, documents, report, ledger)
    assert passed["module_quality_passed"] is True
    assert passed["module_acceptance_passed"] is False
    assert passed["metrics"]["complete_deliveries"] == 30
    assert passed["metrics"]["supported_distinct_facts"] == passed["metrics"]["distinct_fact_count"]
    for cid in ("c0", "c1", "c2", "c3"):
        artifact = runs[cid]["artifact"]
        artifact["visual_evidence_audit"]["artifact_binding"] = "stale"
        reviews[cid]["artifact_sha256"] = digest(artifact)
    bind(report, runs, ledger)
    stale = score_module(manifest, runs, reviews, documents, report, ledger)
    assert stale["metrics"]["complete_deliveries"] == 26
    assert not stale["module_quality_passed"]
    runs["c0"]["tool_calls"][0]["invocation_origin"] = "server_required"
    # An unbound tool edit cannot borrow the same good source-review verdict.
    assert not score_module(manifest, runs, reviews, documents, report, ledger)["module_quality_passed"]
    bind(report, runs, ledger)
    reviews["c0"]["teaching_artifact_usable"] = None
    result = score_module(manifest, runs, reviews, documents, report, ledger)
    assert all(result["execution"]["gates"].values())
    assert result["module_quality_passed"] is False
    reviews["c0"].update(teaching_artifact_usable=True, reviewer_type="self_source_review")
    result = score_module(manifest, runs, reviews, documents, report, ledger)
    assert "manual_source_review_required:c0" in result["issues"]
    assert result["metrics"]["citation_support_rate"] is None
