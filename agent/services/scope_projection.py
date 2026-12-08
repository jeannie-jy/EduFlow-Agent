"""Project reviewed delivery controls out of a material evidence contract.

This is a typed, monotone transformation of an existing review, not a new
semantic review. It cannot remove applicability premises or rejected teaching
questions, and retains the original teacher instruction as a delivery control.
"""

from copy import deepcopy

from services.query_plan import build_query_plan, validate_query_plan
from services.question_outline import project_question_outline
from services.task_scope_review import apply_scope_review, scope_review_input
from services.teaching_evidence import digest


def project_reviewed_delivery_controls(topic, plan, receipt):
    if (receipt.get("status") != "rejected"
            or receipt.get("input_binding") != digest(scope_review_input(topic, plan))):
        return None
    response = receipt.get("response") or {}
    issues = receipt.get("scope_issues") or []
    rows = response.get("components") or []
    if (not issues or response.get("plan_verdict") != "supported"
            or response.get("missing_requirements") != []
            or any(row.get("verdict") != "supported" or row.get("scope_kind") not in {
                "teaching_content", "applicability", "delivery_control"} for row in rows)
            or any(issue.get("code") != "non_teaching_component"
                   or issue.get("scope_kind") != "delivery_control" for issue in issues)):
        return None
    query = validate_query_plan(plan["query_plan"], topic)
    dropped = {issue["component_id"] for issue in issues}
    if dropped != {row["component_id"] for row in rows if row["scope_kind"] == "delivery_control"}:
        return None
    components = {c["component_id"]: (g["kind"], c) for g in query["goals"] for c in g["components"]}
    scope = plan["task_scope"]
    anchors = {a["component_id"]: a for a in scope["requirement_anchors"]}
    if any(cid not in components or components[cid][0] != "material"
           or components[cid][1]["role"] != "required_fact" or cid not in anchors for cid in dropped):
        return None
    if (any(d["required_for_component_id"] in dropped for d in scope.get("prerequisite_dependencies", []))
            or any(a["related_requirement_id"] in dropped for a in scope.get("input_assumptions", []))):
        return None  # Never orphan an applicability condition or teacher-given assumption.
    raw, retained = [], []
    for goal in query["goals"]:
        kept = [c for c in goal["components"] if c["component_id"] not in dropped]
        requirements = [c["description"] for c in kept if c["role"] == "required_fact"]
        if not requirements:
            if kept:
                return None
            continue
        raw.append({"description": goal["description"], "kind": goal["kind"], "queries": goal["queries"],
                    "requirements": requirements,
                    "premises": [c["description"] for c in kept if c["role"] == "premise"]})
        retained.append(kept)
    if not any(g["kind"] == "material" for g in raw):
        return None
    projected_query = build_query_plan(raw, topic)
    mapping = {old["component_id"]: new["component_id"]
               for old_group, goal in zip(retained, projected_query["goals"], strict=True)
               for old, new in zip(old_group, goal["components"], strict=True)}
    candidate = deepcopy(plan)
    candidate["query_plan"] = projected_query
    candidate["task_scope"] = {**deepcopy(scope), "topic_sha256": projected_query["topic_sha256"],
        "requirement_anchors": [{**a, "component_id": mapping[a["component_id"]]}
                                for a in scope["requirement_anchors"] if a["component_id"] in mapping],
        "prerequisite_dependencies": [{**d, "component_id": mapping[d["component_id"]],
            "required_for_component_id": mapping[d["required_for_component_id"]]}
            for d in scope.get("prerequisite_dependencies", [])],
        "input_assumptions": [{**a, "related_requirement_id": mapping[a["related_requirement_id"]]}
                              for a in scope.get("input_assumptions", [])]}
    candidate["delivery_controls"] = [{"original_component_id": cid,
        "instruction": components[cid][1]["description"], "teacher_quote": anchors[cid]["task_quote"],
        "scope_kind": "delivery_control"} for cid in sorted(dropped)]
    candidate = project_question_outline(candidate)
    derived = deepcopy(response)
    derived["components"] = [{**row, "component_id": mapping[row["component_id"]]}
                             for row in rows if row["component_id"] in mapping]
    projected_receipt = apply_scope_review(topic, candidate, derived)
    if projected_receipt["status"] != "advisory_accepted":
        return None
    projection = {"kind": "reviewed_delivery_control_projection", "source_input_binding": receipt["input_binding"],
        "source_response_sha256": digest(response), "projected_input_binding": projected_receipt["input_binding"],
        "removed_evidence_component_ids": sorted(dropped), "component_id_mapping": mapping,
        "delivery_instructions_retained": True, "semantic_alignment_verified": False}
    projected_receipt["review_origin"] = "projected_existing_review"
    projected_receipt["projection"] = projection
    candidate["scope_review"] = projected_receipt
    candidate["scope_projection"] = projection
    return candidate
