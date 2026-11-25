"""One scope repair and one new review, with terminal, persistable failures."""

from copy import deepcopy

from services.query_plan import QueryPlanContractError
from services.task_scope import UnrequestedOutputOrder
from services.task_scope_review import apply_scope_review, scope_review_input
from services.teaching_evidence import digest


def protected_requirements(plan, receipt):
    supported = {r["component_id"] for r in receipt["response"]["components"] if r["verdict"] == "supported"
                 and r.get("task_relation") not in {"extra", "uncertain"}
                 and r.get("scope_kind") not in {"delivery_control", "retrieval_preparation"}}
    anchors = {a["component_id"]: a for a in plan.get("task_scope", {}).get("requirement_anchors", [])}
    protected = {}
    for goal in plan.get("query_plan", {}).get("goals", []):
        for component in goal["components"]:
            cid = component["component_id"]
            if component["role"] == "required_fact" and cid in supported and cid in anchors:
                quote = anchors[cid]["task_quote"]
                # One clause may contain several distinct reviewed questions;
                # keying only by quote silently discarded all but the last.
                protected[(quote, goal["kind"], component["description"])] = {"task_quote": quote, "prior_kind": goal["kind"],
                    "prior_planner_question": component["description"]}
    return list(protected.values())


def retains_protected_requirements(plan, protected):
    anchors = {a["component_id"]: a["task_quote"]
               for a in plan.get("task_scope", {}).get("requirement_anchors", [])}
    actual = [(anchors.get(c["component_id"], ""), g["kind"], c["description"])
              for g in plan.get("query_plan", {}).get("goals", [])
              for c in g["components"] if c["role"] == "required_fact"]
    # A valid source quote may expand or contract within the teacher sentence.
    # Existing exact-quote repairs may narrow question wording and still need
    # independent semantic review. Changed quotes require the reviewed question
    # and kind to remain unchanged before that review can be attempted.
    return all(any(p["task_quote"] == quote or
                   (bool(quote) and (p["task_quote"] in quote or quote in p["task_quote"]) and p["prior_kind"] == kind
                    and p["prior_planner_question"] == question)
                   for quote, kind, question in actual) for p in protected)


CONTRACT_ERRORS = {"invalid_scoped_goals", "invalid_task_scope_topic", "explicit_task_scope_required",
    "invalid_task_scope", "invalid_scoped_requirements", "invalid_scoped_premises",
    "requirement_task_anchor_required", "invalid_task_scope_text", "task_anchor_not_in_user_request",
    "prerequisite_dependency_required", "unknown_prerequisite_requirement", "invalid_premise_basis",
    "source_condition_task_quote_must_be_empty",
    "unknown_teacher_quote_id", "unrequested_edge_batch_assumption", "unrequested_output_order",
    "invalid_query_plan", "invalid_query_goal_fields", "invalid_query_plan_text", "invalid_query_goal_kind",
    "query_plan_list_budget", "duplicate_query_plan_component", "duplicate_query_goal"}


async def resolve_scope(topic, initial, *, normalize, review, replan, project_controls=False):
    trace = {"schema_version": "scope-replanning-v3", "repair_limit": 1, "repair_attempts": 0,
             "protection_policy": "teacher_anchors_plus_independent_review",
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
        except (ValueError, TypeError, KeyError) as error:
            code = str(error) if str(error) in CONTRACT_ERRORS else "invalid_task_scope_contract"
            event["contract_error"] = code
            feedback = {"code": code}
            if isinstance(error, (QueryPlanContractError, UnrequestedOutputOrder)):
                event["contract_details"] = deepcopy(error.details)
                feedback["contract_details"] = deepcopy(error.details)
        else:
            event["candidate"] = scope_review_input(topic, candidate)["teaching_plan"]
            event["candidate_binding"] = digest(event["candidate"])
            if not retains_protected_requirements(candidate, protected):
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
            if attempt == 1 and project_controls:
                from services.scope_projection import project_reviewed_delivery_controls

                projected = project_reviewed_delivery_controls(topic, candidate, receipt)
                if projected is not None:
                    event["control_projection"] = deepcopy(projected["scope_projection"])
                    candidate = projected
                    return finish("scope_accepted_after_control_projection", accepted=True)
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
