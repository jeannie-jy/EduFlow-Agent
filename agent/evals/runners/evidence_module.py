"""Final module-quality supplement; never grants runtime/product acceptance."""

import math

from evals.case_execution import successful_model_retrieval
from services.teaching_evidence import digest


def score_module(manifest, runs, reviews, documents, report, ledger):
    from evals.runners.teaching_rag_v2 import score

    result = score(manifest, runs, reviews, documents)
    execution = execution_summary(manifest, runs, report, ledger)
    result["execution"] = execution
    result["module_quality_passed"] = result["rag_quality_passed"] and all(execution["gates"].values())
    result["module_acceptance_passed"] = False  # Runtime and engineering evidence remain separate.
    return result


def _number(value):
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def _bound(expected, value):
    try:
        return expected == digest(value)
    except (TypeError, ValueError):
        return False


def execution_summary(manifest, runs, report, ledger):
    issues, durations = [], []
    model_selected = server_calls = repaired = 0
    expected = {c["case_id"] for c in manifest["cases"]}
    positives = {c["case_id"] for c in manifest["cases"] if c["kind"] == "positive"}
    if manifest.get("module_acceptance_protocol") != "evidence-module-v1":
        issues.append("frozen_module_protocol_required")
    if (manifest.get("evaluation_profile") or {}).get("network") is not False:
        issues.append("frozen_network_disabled_profile_required")
    limits = (manifest.get("evaluation_profile") or {}).get("workflow_budget")
    if (not isinstance(limits, dict) or type(limits.get("max_tokens")) is not int or limits["max_tokens"] <= 0
            or not _number(limits.get("max_cost_usd")) or limits["max_cost_usd"] == 0):
        issues.append("frozen_workflow_limits_required")
        limits = None
    if (set(runs) != expected or set(report.get("results", {})) != expected
            or report.get("manifest_sha256") != digest(manifest)
            or report.get("run_complete") is not True or report.get("budget_stopped") is not False
            or report.get("quality_stopped") is True
            or report.get("independent_acceptance") is not True):
        issues.append("complete_bound_independent_run_required")
    for cid, run in runs.items():
        workflow = run.get("workflow_budget") or {}
        if not isinstance(workflow, dict):
            workflow = {}
        if (limits is None or any(workflow.get(k) != limits[k] for k in ("max_tokens", "max_cost_usd"))
                or workflow.get("exceeded") is not False
                or type(workflow.get("used_tokens")) is not int or workflow["used_tokens"] < 0
                or workflow["used_tokens"] > limits["max_tokens"]):
            issues.append(f"missing_or_changed_workflow_budget:{cid}")
        if not _bound(report.get("results", {}).get(cid, {}).get("case_result_sha256"), run):
            issues.append(f"unbound_execution:{cid}")
        duration = run.get("duration_ms")
        if not _number(duration) or duration == 0:
            issues.append(f"missing_or_invalid_latency:{cid}")
        else:
            durations.append(duration)
        retrieval = run.get("retrieval") or {}
        for event in (retrieval.get("fact_revision") or {}).get("retrievals", []):
            web = event.get("web_retrieval")
            if web is not None and (not isinstance(web, dict) or web.get("status") != "disabled"
                                    or web.get("queries") or web.get("search_requests")
                                    or web.get("extract_requests")):
                issues.append(f"web_activity_in_network_disabled_run:{cid}")
        calls = run.get("tool_calls")
        if not isinstance(calls, list):
            issues.append(f"missing_tool_trace:{cid}")
            calls = []
        selected = False
        for call in calls:
            if not isinstance(call, dict) or call.get("invocation_origin") not in {"model", "server_required"}:
                issues.append(f"invalid_tool_origin:{cid}")
                continue
            if call.get("tool") not in {"retrieve_evidence", "material_lookup", "get_project_context"}:
                issues.append(f"unexpected_tool:{cid}")
            if call["invocation_origin"] == "server_required":
                server_calls += 1
            elif successful_model_retrieval(call):
                selected = True
        model_selected += int(cid in positives and selected)
        attempts = (run.get("artifact", {}).get("visual_evidence_audit", {}).get("repair") or {}).get("attempts", 0)
        if type(attempts) is not int or not 0 <= attempts <= 1:
            issues.append(f"invalid_repair_count:{cid}")
        repaired += int(bool(attempts))
    requests = ledger.get("requests")
    if not isinstance(requests, list) or not requests:
        issues.append("usage_requests_required")
        requests = []
    input_tokens = output_tokens = 0
    for row in requests:
        if (not isinstance(row, dict) or row.get("usage_complete") is not True
                or type(row.get("input_tokens")) is not int or row["input_tokens"] <= 0
                or type(row.get("output_tokens")) is not int or row["output_tokens"] < 0):
            issues.append("complete_provider_usage_required")
        else:
            input_tokens += row["input_tokens"]
            output_tokens += row["output_tokens"]
    cost, limit = ledger.get("reserved_upper_cny"), ledger.get("limit_cny")
    if (not _bound(report.get("cost_ledger_sha256"), ledger) or not _number(cost) or not _number(limit)
            or limit == 0 or cost > limit or report.get("reserved_upper_cny") != cost):
        issues.append("bound_within_limit_cost_ledger_required")
    rate = model_selected / len(positives) if positives else None
    return {"issues": sorted(set(issues)), "metrics": {
        "model_tool_selection_rate": rate, "model_selected_cases": model_selected,
        "model_tool_applicable_cases": len(positives),
        "server_required_calls": server_calls, "duration_case_count": len(durations),
        "p95_latency_ms": sorted(durations)[math.ceil(len(durations) * .95) - 1] if durations else None,
        "mean_latency_ms": sum(durations) / len(durations) if durations else None,
        "visual_repair_rate": repaired / len(runs) if runs else None,
        "provider_requests": len(requests), "input_tokens": input_tokens, "output_tokens": output_tokens,
        "conservative_cost_cny": cost},
        "gates": {"model_tool_selection": len(positives) == 30 and rate >= .9,
                  "execution_evidence": not issues}, "provider_calls": 0}
