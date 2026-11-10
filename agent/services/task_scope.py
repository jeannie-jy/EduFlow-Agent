"""Bind mandatory retrieval questions to the task, retaining optional teaching ideas.

Literal anchors and prerequisite links are structural checks, not proof that the
planner interpreted the user's intent correctly. No source or evaluation answer
is used here; evidence still has to support every accepted factual claim.
"""

from __future__ import annotations

import re

from services.query_plan import build_query_plan, query_goals_schema

SOURCE_CONTEXT_SCOPE_RULE = (
    "区分来源理解准备与教学前提：为读懂资料查找声明、初始化约定、上下文或某符号含义的来源，"
    "通常属于原问题的检索/解释过程，不因需要查找就新增独立premise。"
    "教师仅要求说明某语义或定位代码条件时，不自动增加该语义对其他部分的影响、"
    "两部分之间的依赖或表示方式普适性问题。"
    "若教师明确询问这些依赖或适用条件，仍须完整保留；真正决定所请求结论是否成立的必要限制也须核查。"
    "不能将事实应保留的真实条件删除，只是不把所有理解资料的准备步骤变成额外必教目标。"
    "区分教学内容与条件性交付规范：引用原文、缺证时说明不足、不要编造等要求，"
    "应约束交付方式，不另建必须由资料回答的事实或适用前提。"
    "不能把‘如果证据不足则保留缺口’改成‘必须找出哪些内容没有证据’，"
    "也不能预设一定存在缺口或要求资料证明自身完整。"
    "分别说明源码表达式与文档预期结果，不等于要求证明两者一致；"
    "除非教师要求比较或核验一致性，不能借‘用原文支持’新增这种独立证明任务。"
    "适用前提的依赖主体是所教算法、定理或操作，不是讲解者能否取得资料。"
    "先假设所给资料已全部可读，再判断该条件是否仍会改变被讲解结论的成立范围；"
    "源码是否齐全、能否找到原文、片段是否含完整定义属于证据收集状态，"
    "不能因为讲解需要原文就将其升级为算法适用前提。"
    "按指定资料的书写顺序说明、忠实采用该实现而非其他实现惯例，是回答方式；"
    "不另建‘是否应按原文顺序’的适用前提。教师明确要求比较文本顺序与执行顺序时，仍须保留比较问题。"
    "若教师明确要求列出资料遗漏、比较覆盖范围或核验一个保证，则这些仍是真实待回答问题，不能删除。"
)


def teacher_quote_options(topic: str) -> list[str]:
    """Closed exact clauses for short requests; never silently clip long tasks."""
    clauses = list(dict.fromkeys(part.strip() for part in re.split(r"[，。；！？\n]+", topic) if part.strip()))
    if not clauses or len(clauses) > 32 or any(len(part) > 240 for part in clauses):
        return []
    return list(dict.fromkeys(([topic] if 0 < len(topic) <= 240 else []) + clauses))


def teacher_quote_choices(topic: str) -> dict[str, str]:
    """Short immutable selectors; selecting one never certifies scope meaning."""
    return {f"T{index}": quote for index, quote in enumerate(teacher_quote_options(topic), 1)}


def scoped_goals_schema(topic: str | None = None, *, use_quote_ids: bool = False) -> dict:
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
        if use_quote_ids:
            choices = list(teacher_quote_choices(topic))
            for field, values in (("requirements", choices), ("premises", ["", *choices])):
                row = item["properties"][field]["items"]
                del row["properties"]["task_quote"]
                row["properties"]["task_quote_id"] = {"type": "string", "enum": values}
                row["required"] = ["task_quote_id" if key == "task_quote" else key for key in row["required"]]
    return schema


def _text(value) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 240:
        raise ValueError("invalid_task_scope_text")
    return value.strip()


def _task_quote(row, topic):
    if "task_quote_id" not in row:
        return row["task_quote"]
    choice = row["task_quote_id"]
    if choice == "":
        return ""
    choices = teacher_quote_choices(topic)
    if not isinstance(choice, str) or choice not in choices:
        raise ValueError("unknown_teacher_quote_id")
    return choices[choice]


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
            if not isinstance(row, dict) or set(row) not in ({"question", "task_quote"}, {"question", "task_quote_id"}):
                raise ValueError("requirement_task_anchor_required")
            question, quote = _text(row["question"]), _text(_task_quote(row, topic))
            questions.append(question)
            if raw["scope"] == "requested":
                start = topic.find(quote)
                if start < 0:
                    raise ValueError("task_anchor_not_in_user_request")
                anchors.append({"component_id": f"{gid}.c{index}", "task_quote": quote,
                                "start": start, "end": start + len(quote)})
        for row in premises:
            legacy_fields = {"question", "required_for", "necessity"}
            if not isinstance(row, dict) or set(row) not in (
                legacy_fields, legacy_fields | {"basis", "task_quote"}, legacy_fields | {"basis", "task_quote_id"}
            ):
                raise ValueError("prerequisite_dependency_required")
            question, necessity = _text(row["question"]), _text(row["necessity"])
            target = row["required_for"]
            if type(target) is not int or not 1 <= target <= len(questions):
                raise ValueError("unknown_prerequisite_requirement")
            basis = row.get("basis", "source_applicability")  # Older plans retain source obligations.
            if not isinstance(basis, str) or basis not in {"source_applicability", "teacher_given"}:
                raise ValueError("invalid_premise_basis")
            if basis == "teacher_given":
                quote = _text(_task_quote(row, topic))
                start = topic.find(quote)
                if start < 0:
                    raise ValueError("task_anchor_not_in_user_request")
                if raw["scope"] == "requested":
                    inputs.append({"task_quote": quote, "start": start, "end": start + len(quote),
                                   "related_requirement_id": f"{gid}.c{target}",
                                   "source_verification_required": False})
                continue
            if "basis" in row and _task_quote(row, topic) != "":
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
