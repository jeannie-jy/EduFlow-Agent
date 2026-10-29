"""Bind mandatory retrieval questions to the task, retaining optional teaching ideas.

Literal anchors and prerequisite links are structural checks, not proof that the
planner interpreted the user's intent correctly. No source or evaluation answer
is used here; evidence still has to support every accepted factual claim.
"""

from __future__ import annotations

import re

from services.query_plan import build_query_plan, query_goals_schema


def teacher_quote_options(topic: str) -> list[str]:
    """Closed exact clauses for short requests; never silently clip long tasks."""
    clauses = list(dict.fromkeys(part.strip() for part in re.split(r"[，。；！？\n]+", topic) if part.strip()))
    if not clauses or len(clauses) > 32 or any(len(part) > 240 for part in clauses):
        return []
    return list(dict.fromkeys(([topic] if 0 < len(topic) <= 240 else []) + clauses))


def scoped_goals_schema(topic: str | None = None) -> dict:
    schema = query_goals_schema()
    item = schema["items"]
    text = {"type": "string", "minLength": 1, "maxLength": 240}
    item["properties"]["scope"] = {"type": "string", "enum": ["requested", "optional_extension"]}
    item["required"].append("scope")
    item["properties"]["requirements"]["items"] = {
        "type": "object", "properties": {"question": text, "task_quote": text},
        "required": ["question", "task_quote"], "additionalProperties": False}
    item["properties"]["premises"]["items"] = {
        "type": "object", "properties": {"question": text,
            "required_for": {"type": "integer", "minimum": 1, "maximum": 4}, "necessity": text,
            "basis": {"type": "string", "enum": ["source_applicability", "teacher_given"]},
            "task_quote": {"type": "string", "maxLength": 240}},
        "required": ["question", "required_for", "necessity", "basis", "task_quote"], "additionalProperties": False}
    options = teacher_quote_options(topic) if isinstance(topic, str) else []
    if options:
        item["properties"]["requirements"]["items"]["properties"]["task_quote"] = {
            "type": "string", "enum": options}
        item["properties"]["premises"]["items"]["properties"]["task_quote"] = {
            "type": "string", "enum": ["", *options]}
    return schema


def _text(value) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 240:
        raise ValueError("invalid_task_scope_text")
    return value.strip()


def build_scoped_plan(raw_goals, topic: str) -> tuple[dict, dict]:
    if not isinstance(raw_goals, list) or not 1 <= len(raw_goals) <= 8:
        raise ValueError("invalid_scoped_goals")
    if not isinstance(topic, str) or not topic.strip():
        raise ValueError("invalid_task_scope_topic")
    mandatory, anchors, conditions, extensions, inputs = [], [], [], [], []
    for raw in raw_goals:
        if not isinstance(raw, dict) or set(raw) != {
            "description", "kind", "scope", "requirements", "premises", "queries"
        }:
            raise ValueError("explicit_task_scope_required")
        if not isinstance(raw["scope"], str) or raw["scope"] not in {"requested", "optional_extension"}:
            raise ValueError("invalid_task_scope")
        requirements, premises = raw["requirements"], raw["premises"]
        if not isinstance(requirements, list) or not 1 <= len(requirements) <= 4:
            raise ValueError("invalid_scoped_requirements")
        if not isinstance(premises, list) or len(premises) > 3:
            raise ValueError("invalid_scoped_premises")
        questions, prerequisite_questions = [], []
        gid = f"g{len(mandatory) + 1}"
        for index, row in enumerate(requirements, 1):
            if not isinstance(row, dict) or set(row) != {"question", "task_quote"}:
                raise ValueError("requirement_task_anchor_required")
            question, quote = _text(row["question"]), _text(row["task_quote"])
            questions.append(question)
            if raw["scope"] == "requested":
                start = topic.find(quote)
                if start < 0:
                    raise ValueError("task_anchor_not_in_user_request")
                anchors.append({"component_id": f"{gid}.c{index}", "task_quote": quote,
                                "start": start, "end": start + len(quote)})
        for row in premises:
            legacy_fields = {"question", "required_for", "necessity"}
            if not isinstance(row, dict) or set(row) not in (legacy_fields, legacy_fields | {"basis", "task_quote"}):
                raise ValueError("prerequisite_dependency_required")
            question, necessity = _text(row["question"]), _text(row["necessity"])
            target = row["required_for"]
            if type(target) is not int or not 1 <= target <= len(questions):
                raise ValueError("unknown_prerequisite_requirement")
            basis = row.get("basis", "source_applicability")  # Older plans retain source obligations.
            if not isinstance(basis, str) or basis not in {"source_applicability", "teacher_given"}:
                raise ValueError("invalid_premise_basis")
            if basis == "teacher_given":
                quote = _text(row["task_quote"])
                start = topic.find(quote)
                if start < 0:
                    raise ValueError("task_anchor_not_in_user_request")
                if raw["scope"] == "requested":
                    inputs.append({"task_quote": quote, "start": start, "end": start + len(quote),
                                   "related_requirement_id": f"{gid}.c{target}",
                                   "source_verification_required": False})
                continue
            if "basis" in row and row["task_quote"] != "":
                raise ValueError("source_condition_task_quote_must_be_empty")
            prerequisite_questions.append(question)
            if raw["scope"] == "requested":
                conditions.append({"component_id": f"{gid}.p{len(prerequisite_questions)}",
                    "required_for_component_id": f"{gid}.c{target}", "necessity": necessity})
        canonical = {key: raw[key] for key in ("description", "kind", "queries")}
        canonical.update(requirements=questions, premises=prerequisite_questions)
        # Optional suggestions must still be valid, bounded questions. They are
        # retained for review and cannot inflate the mandatory evidence budget.
        build_query_plan([canonical], topic)
        if raw["scope"] == "requested":
            mandatory.append(canonical)
        else:
            extensions.append(canonical)
    plan = build_query_plan(mandatory, topic)
    return plan, {"schema_version": "task-scope-v3", "topic_sha256": plan["topic_sha256"],
        "semantic_alignment_verified": False, "requirement_anchors": anchors,
        "prerequisite_dependencies": conditions, "optional_extensions": extensions, "input_assumptions": inputs}
