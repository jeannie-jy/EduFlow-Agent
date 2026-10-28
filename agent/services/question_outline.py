"""Project the teaching outline from bounded required questions, before review.

The planner may propose questions, but cannot add independent lesson sections
outside that contract. The questions still require semantic scope review.
"""

from copy import deepcopy

from services.teaching_evidence import digest


def project_question_outline(plan):
    result = deepcopy(plan)
    goals = result["query_plan"]["goals"]
    outline = []
    for index, goal in enumerate(goals, 1):
        components = goal["components"]
        requirements = [c["description"] for c in components if c["role"] == "required_fact"]
        # A short fact question needs no compulsory introductory/theory frames.
        # Explicit simulation goals retain room for a multi-step demonstration.
        count = max(1, (len(requirements) + 1) // 2)
        if goal["kind"] == "simulation":
            count = max(3, count)
        outline.append({"step": index, "title": requirements[0][:120],
                        "key_points": [c["description"] for c in components],
                        "estimated_frames": count})
    result["question_outline"] = {"schema_version": "question-outline-v1",
        "original_outline_sha256": digest(result.get("outline", [])),
        "query_plan_digest": result["query_plan"]["plan_digest"],
        "component_ids": [c["component_id"] for g in goals for c in g["components"]],
        "semantic_alignment_verified": False}
    result["outline"] = outline
    result["objectives"] = [g["description"] for g in goals]
    result["estimated_total_frames"] = min(12, max(2, sum(s["estimated_frames"] for s in outline)))
    return result
