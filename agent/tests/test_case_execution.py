import pytest

from evals.case_execution import (
    record_case_execution,
    stop_for_initial_recall_failure,
    stop_for_known_quality_failure,
)
from services.visual_evidence import POLICY, binding


def report():
    return {"expected_cases": 3, "completed_cases": 0, "results": {cid: {} for cid in ("first", "second", "third")},
            "quality_acceptance_passed": False}


def test_scope_refusal_does_not_abort_next_case_or_count_as_completed():
    data = report()
    assert not record_case_execution(data, "first", {"planning_failure": {"code": "task_scope_review_rejected"}})
    assert not record_case_execution(data, "second", {})
    assert not record_case_execution(data, "third", {})
    assert data["processed_cases"] == 3 and data["completed_cases"] == 2 and data["failed_cases"] == 1
    assert data["all_cases_processed"] and not data["run_complete"]
    assert not data["quality_acceptance_passed"]
    assert data["results"]["first"]["planning_failure"]["code"] == "task_scope_review_rejected"


@pytest.mark.parametrize("failure,budget", [({"code": "budget_exceeded"}, False), (None, True)])
def test_budget_stop_halts_group_and_marks_current_case_incomplete(failure, budget):
    data = report()
    assert record_case_execution(data, "first", {"planning_failure": failure}, budget_stopped=budget)
    assert data["completed_cases"] == 0 and data["budget_stopped"]
    assert data["results"]["first"]["incomplete"]


def test_all_workflows_returning_does_not_claim_semantic_acceptance():
    data = report()
    for cid in data["results"]:
        assert not record_case_execution(data, cid, {})
    assert data["run_complete"] and data["all_cases_processed"]
    assert not data["quality_acceptance_passed"]


def test_unpriced_model_identity_failure_stops_without_completion():
    data = report()
    data["model_identity_failed"] = True
    assert record_case_execution(data, "first", {})
    assert data["completed_cases"] == 0


def valid_run():
    artifact = {"citation_audit": {"status": "structure_checked"}, "teaching_evidence_pack": {},
                "visual_evidence_policy": POLICY}
    artifact["visual_evidence_audit"] = {
        "status": "advisory_supported", "artifact_binding": binding(artifact, artifact["teaching_evidence_pack"])}
    return {"artifact": artifact, "tool_calls": [
        {"tool": "retrieve_evidence", "invocation_origin": "model", "status": "ok",
         "retrieval_outcome": {"status": "ok", "source_count": 1}}]}


@pytest.mark.parametrize("kind", ["delivery", "model_selection", "empty_retrieval"])
def test_fourth_known_positive_failure_stops_before_gate_becomes_unreachable(kind):
    data = {"results": {f"c{i}": {} for i in range(4)}}
    for i in range(4):
        run = valid_run()
        if kind == "delivery":
            run["module_errors"] = {"frames": "failed"}
        elif kind == "model_selection":
            run["tool_calls"][0]["invocation_origin"] = "server_required"
        else:
            run["tool_calls"][0]["retrieval_outcome"]["source_count"] = 0
        stopped = stop_for_known_quality_failure(data, {"case_id": f"c{i}", "kind": "positive"},
                                                run, mode="formal", positive_total=30)
        assert stopped is (i == 3)
    assert data["quality_stopped"] is True
    assert "budget_stopped" not in data


def test_boundary_refusal_is_not_a_positive_delivery_failure():
    data = report()
    assert not stop_for_known_quality_failure(data, {"case_id": "first", "kind": "boundary"},
                                             {"module_errors": {"frames": "no evidence"}}, mode="formal")
    assert "futility_counts" not in data


def test_diagnostic_failure_stops_immediately_and_success_does_not_certify_semantics():
    data = report()
    assert not stop_for_known_quality_failure(data, {"case_id": "first"}, valid_run(), mode="diagnostic")
    failed = valid_run()
    failed["planning_failure"] = {"code": "task_scope_review_rejected"}
    assert stop_for_known_quality_failure(data, {"case_id": "second"}, failed, mode="diagnostic")
    assert data["quality_stop_reason"] == "diagnostic_delivery_condition_failed"
    assert not data["quality_acceptance_passed"]


def test_single_returned_diagnostic_that_fails_delivery_does_not_complete_run():
    data = {"expected_cases": 1, "completed_cases": 0, "results": {"only": {}}}
    assert not record_case_execution(data, "only", {})
    assert data["run_complete"]
    assert stop_for_known_quality_failure(data, {"case_id": "only"}, {}, mode="diagnostic")
    assert data["all_cases_processed"] and not data["run_complete"]


def test_historical_execution_without_new_protocol_is_unchanged():
    data = report()
    assert not stop_for_known_quality_failure(data, {"case_id": "first"}, {}, mode=None)
    assert data == report()


def test_recall_stop_counts_only_verified_misses_and_preserves_threshold(monkeypatch):
    stage = {"hits": None, "required": 4}
    monkeypatch.setattr("evals.graders.evidence_spans.diagnose",
                        lambda *_: {"stages": {"initial_top5": stage.copy()}})
    data = report()
    run = {"retrieval": {}, "source_bindings": []}
    for cid, hits, expected_stop in (("first", None, False), ("second", 3, False), ("third", 2, True)):
        stage["hits"] = hits
        case = {"case_id": cid, "kind": "positive", "required_facts": []}
        assert stop_for_initial_recall_failure(data, case, run, {}, total_required=20) is expected_stop
    assert data["initial_recall_at_5_upper_bound"] == {"hits": 17, "required": 20}
    assert data["quality_stop_reason"] == "initial_recall_at_5_gate_impossible"
