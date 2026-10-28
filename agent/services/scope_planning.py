"""One scope repair and one new review, with terminal, persistable failures."""

from copy import deepcopy

from services.task_scope_review import apply_scope_review, scope_review_input
from services.teaching_evidence import digest


def protected_requirements(plan, receipt):
    supported = {r["component_id"] for r in receipt["response"]["components"] if r["verdict"] == "supported"}
    return [c["description"] for g in plan.get("query_plan", {}).get("goals", [])
            for c in g["components"] if c["role"] == "required_fact" and c["component_id"] in supported]


async def resolve_scope(topic, initial, *, normalize, review, replan):
    trace = {"schema_version": "scope-replanning-v1", "repair_limit": 1, "repair_attempts": 0,
             "review_attempts": 0, "attempts": [], "semantic_alignment_verified": False}
    candidate = deepcopy(initial)
    protected = []

    def finish(reason, accepted=False):
        trace["status"] = "advisory_accepted" if accepted else "rejected"
        trace["stop_reason"] = reason
        candidate["scope_replanning"] = trace
        return candidate, None if accepted else {"code": reason, "repair_attempts": trace["repair_attempts"],
                                                "review_attempts": trace["review_attempts"]}

    for attempt in range(2):
        event = {"phase": "initial" if attempt == 0 else "repair"}
        trace["attempts"].append(event)
        try:
            candidate = normalize(candidate)
        except (ValueError, TypeError, KeyError):
            event["contract_error"] = "invalid_task_scope_contract"
            feedback = {"code": "invalid_task_scope_contract"}
        else:
            event["candidate"] = scope_review_input(topic, candidate)["teaching_plan"]
            event["candidate_binding"] = digest(event["candidate"])
            actual = {c["description"] for g in candidate.get("query_plan", {}).get("goals", [])
                      for c in g["components"] if c["role"] == "required_fact"}
            if not set(protected) <= actual:
                return finish("scope_repair_dropped_required_question")
            try:
                trace["review_attempts"] += 1
                receipt = apply_scope_review(topic, candidate, await review(candidate))
            except Exception as error:
                return finish("budget_exceeded" if getattr(error, "code", None) == "budget_exceeded" else "scope_review_failed")
            candidate["scope_review"] = receipt
            event["review"] = receipt
            if receipt["status"] == "advisory_accepted":
                return finish("scope_accepted_after_repair" if attempt else "scope_accepted", accepted=True)
            feedback = receipt
            protected = protected_requirements(candidate, receipt)
        if attempt == 1:
            return finish("task_scope_review_rejected")
        trace["repair_attempts"] += 1
        try:
            repaired = await replan(candidate, feedback, protected)
            if not isinstance(repaired, dict):
                return finish("invalid_scope_repair_response")
            candidate = repaired
        except Exception as error:
            return finish("budget_exceeded" if getattr(error, "code", None) == "budget_exceeded" else "scope_repair_failed")
    raise AssertionError("bounded_scope_loop_exhausted")
