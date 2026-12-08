"""Deterministic Tool Calling selection and execution-envelope grader."""

from __future__ import annotations

from typing import Any

from evals.models import EvalCase


def grade_tool_calls(case: EvalCase, artifact: dict[str, Any]) -> dict[str, Any]:
    if case.tools is None:
        raise ValueError(f"case has no tool expectation: {case.case_id}")
    calls = artifact.get("tool_calls", [])
    if not isinstance(calls, list):
        calls = []
    all_names = [str(call.get("tool") or call.get("name") or "") for call in calls if isinstance(call, dict)]
    names = [str(call.get("tool") or call.get("name") or "") for call in calls
             if isinstance(call, dict) and call.get("invocation_origin", "model") == "model"]
    statuses = [str(call.get("status") or "") for call in calls if isinstance(call, dict)]
    def canonical(name):
        return "retrieve_evidence" if name == "knowledge_search" else name

    expected = {canonical(name) for name in case.tools.expected_tools}
    forbidden = {canonical(name) for name in case.tools.forbidden_tools}
    selected = {canonical(name) for name in names}
    all_selected = {canonical(name) for name in all_names}
    selection_ok = expected.issubset(selected)
    forbidden_ok = not bool(forbidden & all_selected)
    no_tool_ok = bool(names) or case.tools.allow_no_tool
    status_ok = all(status in case.tools.expected_statuses for status in statuses)
    budget_ok = len(all_names) <= case.tools.max_calls
    issues = []
    if not selection_ok:
        issues.append(f"missing expected tools: {sorted(expected - selected)}")
    if not forbidden_ok:
        issues.append(f"forbidden tools selected: {sorted(forbidden & all_selected)}")
    if not no_tool_ok:
        issues.append("no tool selected when a tool was required")
    if not status_ok:
        issues.append("unexpected tool execution status")
    if not budget_ok:
        issues.append(f"tool call count {len(all_names)} exceeds {case.tools.max_calls}")
    metrics = {
        "tool_selection_pass": selection_ok,
        "forbidden_tool_pass": forbidden_ok,
        "tool_status_pass": status_ok,
        "tool_budget_pass": budget_ok,
        "tool_call_count": len(all_names),
        "model_tool_call_count": len(names),
        "server_required_call_count": len(all_names) - len(names),
    }
    return {
        "case_id": case.case_id,
        "tags": case.tags,
        "passed": all([selection_ok, forbidden_ok, no_tool_ok, status_ok, budget_ok]),
        "metrics": metrics,
        "issues": issues,
    }
