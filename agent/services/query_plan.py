"""Bounded, topic-bound retrieval goals; independent eval gold never enters here."""

from __future__ import annotations

import hashlib
import json

VERSION = "query-plan-v1"
KINDS = {"material", "simulation", "example_provenance"}


class QueryPlanContractError(ValueError):
    """Machine-readable bounds without copying potentially sensitive task text."""

    def __init__(self, code, *, field, minimum, maximum, actual_count):
        super().__init__(code)
        self.details = {"field": field, "minimum": minimum, "maximum": maximum, "actual_count": actual_count}


def query_goals_schema() -> dict:
    text = {"type": "string", "minLength": 1, "maxLength": 240}
    return {"type": "array", "minItems": 1, "maxItems": 8, "items": {
        "type": "object", "properties": {
            "description": text, "kind": {"type": "string", "enum": sorted(KINDS)},
            "requirements": {"type": "array", "minItems": 1, "maxItems": 4, "items": text},
            "premises": {"type": "array", "maxItems": 3, "items": text},
            "queries": {"type": "array", "minItems": 1, "maxItems": 2,
                        "items": {"type": "string", "minLength": 1, "maxLength": 400}},
        }, "required": ["description", "kind", "requirements", "premises", "queries"],
        "additionalProperties": False,
    }}


def _text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("invalid_query_plan_text")
    return " ".join(value.split())


def _texts(value, minimum, maximum, limit, *, field):
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise QueryPlanContractError("query_plan_list_budget", field=field, minimum=minimum, maximum=maximum,
                                     actual_count=len(value) if isinstance(value, list) else None)
    values = [_text(item, limit) for item in value]
    if len({item.casefold() for item in values}) != len(values):
        raise QueryPlanContractError("duplicate_query_plan_component", field=field, minimum=minimum,
                                     maximum=maximum, actual_count=len(value))
    return values


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def build_query_plan(raw_goals, topic: str) -> dict:
    if not isinstance(topic, str) or not topic.strip() or not isinstance(raw_goals, list) or not 1 <= len(raw_goals) <= 8:
        raise ValueError("invalid_query_plan")
    goals = []
    for index, raw in enumerate(raw_goals, 1):
        if not isinstance(raw, dict) or set(raw) != {"description", "kind", "requirements", "premises", "queries"}:
            raise ValueError("invalid_query_goal_fields")
        description = _text(raw["description"], 240)
        if not isinstance(raw["kind"], str) or raw["kind"] not in KINDS:
            raise ValueError("invalid_query_goal_kind")
        requirements = _texts(raw["requirements"], 1, 4, 240, field="requirements")
        premises = _texts(raw["premises"], 0, 3, 240, field="premises")
        if {item.casefold() for item in requirements} & {item.casefold() for item in premises}:
            raise QueryPlanContractError("duplicate_query_plan_component", field="requirements/premises",
                                         minimum=0, maximum=0, actual_count=len(
                                             {item.casefold() for item in requirements} & {item.casefold() for item in premises}))
        queries = _texts(raw["queries"], 1, 2, 400, field="queries")
        gid = f"g{index}"
        components = [{"component_id": f"{gid}.c{i}", "description": text, "role": "required_fact"}
                      for i, text in enumerate(requirements, 1)]
        components.extend({"component_id": f"{gid}.p{i}", "description": text, "role": "premise"}
                          for i, text in enumerate(premises, 1))
        goals.append({"goal_id": gid, "description": description, "kind": raw["kind"],
                      "components": components, "queries": queries})
    if len({goal["description"].casefold() for goal in goals}) != len(goals):
        raise ValueError("duplicate_query_goal")
    plan = {"schema_version": VERSION, "topic_sha256": hashlib.sha256(topic.encode()).hexdigest(),
            "goals": goals, "semantic_coverage_verified": False}
    plan["plan_digest"] = _digest(plan)
    return plan


def validate_query_plan(plan, topic: str | None = None) -> dict:
    if not isinstance(plan, dict) or plan.get("schema_version") != VERSION:
        raise ValueError("invalid_query_plan_version")
    if set(plan) != {"schema_version", "topic_sha256", "goals", "semantic_coverage_verified", "plan_digest"}:
        raise ValueError("invalid_query_plan_fields")
    if plan.get("semantic_coverage_verified") is not False:
        raise ValueError("query_plan_is_not_semantic_proof")
    topic_hash = plan.get("topic_sha256")
    if not isinstance(topic_hash, str) or len(topic_hash) != 64 or any(c not in "0123456789abcdef" for c in topic_hash):
        raise ValueError("invalid_query_plan_topic_hash")
    if not isinstance(plan["goals"], list) or not 1 <= len(plan["goals"]) <= 8:
        raise ValueError("query_plan_goal_budget")
    fields = {key: value for key, value in plan.items() if key != "plan_digest"}
    if _digest(fields) != plan["plan_digest"]:
        raise ValueError("changed_query_plan")
    if topic is not None and hashlib.sha256(topic.encode()).hexdigest() != plan["topic_sha256"]:
        raise ValueError("stale_query_plan_topic")
    # Rebuild all server-owned identities; a valid digest alone is not enough.
    goals = plan["goals"]
    try:
        raw = [{"description": goal["description"], "kind": goal["kind"], "queries": goal["queries"],
                "requirements": [item["description"] for item in goal["components"] if item["role"] == "required_fact"],
                "premises": [item["description"] for item in goal["components"] if item["role"] == "premise"]}
               for goal in goals]
    except (KeyError, TypeError) as error:
        raise ValueError("invalid_query_plan_goal") from error
    rebuilt = build_query_plan(raw, topic or "validation-placeholder")
    if rebuilt["goals"] != goals:
        raise ValueError("changed_query_plan_components")
    return json.loads(json.dumps(plan, ensure_ascii=False))


def gap_query_plan(plan: dict, topic: str, missing_component_ids: list[str], *, round_no: int) -> tuple[dict, list[str]]:
    """Keep goal/component identities; refine only missing goals, with two queries."""
    original = validate_query_plan(plan, topic)
    if round_no not in {1, 2}:
        raise ValueError("retrieval_round_budget")
    valid = {item["component_id"] for goal in original["goals"] if goal["kind"] == "material" for item in goal["components"]}
    if not set(missing_component_ids) <= valid:
        raise ValueError("unknown_missing_component")
    missing, raw, focus = set(missing_component_ids), [], []
    for goal in original["goals"]:
        targets = [item for item in goal["components"] if item["component_id"] in missing]
        queries = goal["queries"]
        if targets:
            focus.append(goal["goal_id"])
            # Rotate requests when more than two components are missing; never
            # delete them from the original teaching requirements.
            start = ((round_no - 1) * 2) % len(targets)
            rotated = targets[start:] + targets[:start]
            queries = list(dict.fromkeys([item["description"] for item in rotated[:2]]))
            if round_no == 2:
                queries = []
                for i, item in enumerate(rotated[:2]):
                    contextual = f"{goal['description']} {item['description']}"
                    query = contextual if len(contextual) <= 400 else goal["queries"][i % len(goal["queries"])]
                    if query.casefold() not in {value.casefold() for value in queries}:
                        queries.append(query)
            if len(queries) == 1 and goal["description"].casefold() != queries[0].casefold():
                queries.append(goal["description"])
        raw.append({"description": goal["description"], "kind": goal["kind"], "queries": queries,
                    "requirements": [item["description"] for item in goal["components"] if item["role"] == "required_fact"],
                    "premises": [item["description"] for item in goal["components"] if item["role"] == "premise"]})
    return build_query_plan(raw, topic), focus
