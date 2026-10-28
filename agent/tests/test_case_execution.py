import pytest

from evals.case_execution import record_case_execution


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
