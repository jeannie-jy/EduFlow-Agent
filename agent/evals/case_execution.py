"""Execution accounting, deliberately separate from semantic quality grading."""


def record_case_execution(report, case_id, state, *, budget_stopped=False):
    failure = state.get("planning_failure")
    row = report["results"][case_id]
    report["processed_cases"] = report.get("processed_cases", 0) + 1
    stopped = bool(budget_stopped or report.get("model_identity_failed")
                   or (failure and failure.get("code") == "budget_exceeded"))
    if failure:
        row.update(planning_failure=failure, execution_status="planning_rejected")
        report["failed_cases"] = report.get("failed_cases", 0) + 1
    if stopped:
        row["incomplete"] = True
        if budget_stopped or (failure and failure.get("code") == "budget_exceeded"):
            report["budget_stopped"] = True
        row["execution_status"] = "stopped"
    elif not failure:
        report["completed_cases"] += 1
        row["execution_status"] = "workflow_returned_not_quality_verified"
    report["all_cases_processed"] = report["processed_cases"] == report["expected_cases"]
    report["run_complete"] = report["completed_cases"] == report["expected_cases"]
    return stopped
