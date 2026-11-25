"""Execution accounting, deliberately separate from semantic quality grading."""

from services.visual_evidence import require_valid_visual_audit


def successful_model_retrieval(call):
    if (not isinstance(call, dict) or call.get("tool") != "retrieve_evidence"
            or call.get("invocation_origin") != "model" or call.get("status") != "ok"):
        return False
    outcome = call.get("retrieval_outcome")
    return (isinstance(outcome, dict) and outcome.get("status") == "ok"
            and type(outcome.get("source_count")) is int and outcome["source_count"] > 0)


def visual_delivery_checked(artifact):
    try:
        require_valid_visual_audit(artifact)
    except (ValueError, TypeError, AttributeError):
        return False
    return True


def stop_for_initial_recall_failure(report, case, run, documents, *, total_required):
    """Stop when even perfect recall on all unmeasured facts cannot pass."""
    from evals.graders.evidence_spans import diagnose

    if case.get("kind") != "positive":
        return False
    top5 = diagnose(case["required_facts"], run["retrieval"], run["source_bindings"], documents)["stages"]["initial_top5"]
    report["results"][case["case_id"]]["initial_recall_at_5"] = top5
    # Leave unobserved spans in the optimistic upper bound.
    missed = sum(result["required"] - result["hits"] for row in report["results"].values()
                 if (result := row.get("initial_recall_at_5")) and result["hits"] is not None)
    max_hits = total_required - missed
    report["initial_recall_at_5_upper_bound"] = {"hits": max_hits, "required": total_required}
    if 10 * max_hits >= 9 * total_required:
        return False
    report.update(quality_stopped=True, quality_stop_reason="initial_recall_at_5_gate_impossible", run_complete=False)
    return True


def stop_for_known_quality_failure(report, case, run, *, mode, positive_total=30):
    """Necessary conditions only; never certify semantic quality from structure."""
    if mode not in {"diagnostic", "formal"}:
        return False
    if mode == "formal" and case.get("kind") != "positive":
        return False  # Expected boundary refusal needs source review, not this heuristic.
    artifact = run.get("artifact") or {}
    failed = bool(run.get("planning_failure") or run.get("module_errors")
                  or (artifact.get("citation_audit") or {}).get("status") != "structure_checked"
                  or not visual_delivery_checked(artifact))
    row = report["results"][case["case_id"]]
    row["known_delivery_failure"] = failed
    reason = None
    if mode == "diagnostic" and failed:
        reason = "diagnostic_delivery_condition_failed"
    elif mode == "formal" and case.get("kind") == "positive":
        counts = report.setdefault("futility_counts", {"delivery_failed": 0, "model_selection_failed": 0})
        counts["delivery_failed"] += int(failed)
        calls = run.get("tool_calls")
        calls = calls if isinstance(calls, list) else []
        selected = any(successful_model_retrieval(call) for call in calls)
        counts["model_selection_failed"] += int(not selected)
        # Both frozen gates require >=90%; no estimate of source entailment.
        allowed_failures = positive_total - (9 * positive_total + 9) // 10
        if counts["delivery_failed"] > allowed_failures:
            reason = "complete_delivery_gate_impossible"
        elif counts["model_selection_failed"] > allowed_failures:
            reason = "model_tool_selection_gate_impossible"
    if reason:
        report.update(quality_stopped=True, quality_stop_reason=reason, run_complete=False)
        return True
    return False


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
    report["run_complete"] = (
        report["completed_cases"] == report["expected_cases"]
        and not stopped
        and not report.get("provider_stopped")
        and not report.get("quality_stopped")
    )
    return stopped
