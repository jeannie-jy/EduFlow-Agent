"""Shared, source-bound teaching facts. Structural validity is NOT entailment."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from typing import Any

from services.material_citations import (
    _BIG_O_CLAIM,
    _BOUND_CLAIM,
    _OMEGA_CLAIM,
    _PAGE_CLAIM,
    _THETA_CLAIM,
    _missing_bound_assumptions,
    _missing_cut_safety_parts,
    _missing_list_runtime_assumption,
    _quote_span,
    _unsupported_index_formulas,
    _unsupported_numbers,
    citation_catalog_binding,
)

POLICY = "teaching_evidence_v1"
COMPONENT_POLICY = "teaching_evidence_v2"
WEB_POLICY = "teaching_evidence_v3"
COMPONENT_POLICIES = {COMPONENT_POLICY, WEB_POLICY}
READABLE_POLICIES = {POLICY, *COMPONENT_POLICIES}
_EVIDENCE_LOCATOR = re.compile(r"^(?:page|slide|section):[1-9][0-9]*(?:;|$)")


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def material_only_goals(pack: dict) -> bool:
    goals = pack.get("goals", [])
    return bool(goals) and all(goal.get("kind") == "material" for goal in goals)


def finish_teaching_trace(dsl: dict, pack: dict | None = None) -> dict:
    """A complete lesson ends at the simulator's terminal state, never a model estimate."""
    result = deepcopy(dsl)
    if pack is not None and not any(goal.get("kind") in {"simulation", "example_provenance"} for goal in pack.get("goals", [])):
        if material_only_goals(pack):
            for frame in result.get("frames", []):
                if not isinstance(frame, dict):
                    continue
                snapshot = frame.get("state_snapshot", {})
                visuals = frame.get("visual_objects", [])
                if (isinstance(snapshot, dict) and snapshot.get("algorithm")
                        and isinstance(visuals, list) and visuals and all(isinstance(v, dict)
                        and v.get("type") in {"array", "code_block", "table", "formula"} for v in visuals)):
                    # These source explanations have no requested executable
                    # trace. A hypothetical queue must not assert BFS runtime
                    # invariants just because the model attached that schema.
                    frame["state_snapshot"] = {"phase": snapshot.get("phase", "explanation"), "illustration_only": True}
                    if snapshot.get("note"):
                        frame["state_snapshot"]["note"] = snapshot["note"]
                    for visual in visuals:
                        if visual.get("type") == "array":
                            label = str(visual.get("label") or "数组")
                            if "教学构造示意" not in label:
                                visual["label"] = label + "（教学构造示意）"
                    frame["animations"] = [animation for animation in frame.get("animations", [])
                        if isinstance(animation, dict) and animation.get("type") in {"appear", "disappear", "highlight"}]
        return result  # Explaining source facts does not require a terminal execution frame.
    frames = result.get("frames", [])
    if len(frames) >= 2 and re.search(r"Dijkstra|BFS|广度优先", str(result.get("topic", "")), re.I):
        last = frames[-1]
        last["state_snapshot"] = {"phase": "summary"}
        last["title"] = "推演完成（教学构造例子）"
    return result


def complete_fact_selection(dsl: dict, pack: dict) -> dict:
    """Give omitted material facts their own explanation, preserving existing frames."""
    result = deepcopy(dsl)
    frames = result.setdefault("frames", [])
    if not frames:
        return result
    facts = {fact["fact_id"]: fact for fact in pack["facts"]}
    selected = {fid for frame in frames if isinstance(frame, dict) for fid in frame.get("fact_ids", []) if fid in facts}
    component_mode = pack.get("schema_version") in COMPONENT_POLICIES
    delivered = {goal for fid in selected for goal in facts[fid].get("component_ids", [])} if component_mode else {
        goal for fid in selected for goal in facts[fid]["goal_ids"]}
    used_ids = {frame.get("frame_id") for frame in frames if isinstance(frame, dict)}
    for goal in pack["goals"]:
        if goal["kind"] != "material":
            continue
        required = [c["component_id"] for c in goal["components"]] if component_mode else [goal["goal_id"]]
        binding = "component_ids" if component_mode else "goal_ids"
        for key in required:
            if key in delivered:
                continue
            available = next((fact for fact in pack["facts"] if key in fact.get(binding, [])), None)
            if available is None:
                continue  # Missing evidence stays missing; only existing source-bound facts can be delivered.
            index = len(frames) + 1
            frame_id = f"evidence_{index:03d}"
            while frame_id in used_ids:
                index += 1
                frame_id = f"evidence_{index:03d}"
            used_ids.add(frame_id)
            title = goal.get("description") or "资料事实补充"
            frames.append({"frame_id": frame_id, "title": title, "learning_goal": title,
                "fact_ids": [available["fact_id"]], "narration": available["statement"],
                "visual_objects": [{"id": "evidence_fact", "type": "table", "label": title,
                                    "headers": ["资料事实"], "rows": [[available["statement"]]]}],
                "state_snapshot": {}, "animations": [], "interaction_hooks": [], "checks": [],
                "depends_on_parameters": []})
            delivered.update(available.get(binding, []))
    _align_source_code_highlights(frames, facts)
    return result


def _align_source_code_highlights(frames: list[dict], facts: dict) -> None:
    """Resolve exact, source-bound code excerpts to unique displayed line numbers."""
    def normalize(value):
        return "\n".join(line.strip() for line in value.splitlines() if line.strip())
    for frame in frames:
        if not isinstance(frame, dict):
            continue
        refs = [ref for fid in frame.get("fact_ids", []) if fid in facts
                for ref in facts[fid].get("evidence_refs", [])]
        anchors = []
        for support in frame.get("citation_support", []):
            if not isinstance(support, dict) or not isinstance(support.get("quote"), str):
                continue
            quote = normalize(support["quote"])
            if len(quote) >= 8 and any(support.get("tag") == ref.get("tag")
                    and quote in normalize(ref.get("quote", "")) for ref in refs):
                anchors.append(quote.splitlines())
        for visual in frame.get("visual_objects", []):
            if not isinstance(visual, dict) or visual.get("type") != "code_block":
                continue
            lines = str(visual.get("code", "")).splitlines()
            numbered = [(i + 1, line.strip()) for i, line in enumerate(lines) if line.strip()]
            highlights = set()
            for anchor in anchors:
                matches = [i for i in range(len(numbered) - len(anchor) + 1)
                           if [line for _, line in numbered[i:i + len(anchor)]] == anchor]
                if len(matches) == 1:
                    highlights.update(number for number, _ in numbered[matches[0]:matches[0] + len(anchor)])
            if highlights:
                visual["highlight_lines"] = sorted(highlights)
                for animation in frame.get("animations", []):
                    if (isinstance(animation, dict) and animation.get("type") == "highlight"
                            and animation.get("target") == visual.get("id")):
                        if not isinstance(animation.get("params"), dict):
                            animation["params"] = {}
                        animation["params"]["lines"] = sorted(highlights)


def objectives(plan: dict) -> list[dict]:
    if "query_plan" in plan:
        from services.query_plan import validate_query_plan

        return validate_query_plan(plan["query_plan"])["goals"]
    def kind(value):
        if re.search(r"自建.*(?:例子|示例)|教学构造.*(?:例子|示例)", value):
            return "example_provenance"
        if re.search(r"手动推演|对给定.*(?:执行|运行)|模拟运行|给定.*推演|推演.*(?:给定|数组|小图)", value):
            return "simulation"
        return "material"

    return [{"goal_id": f"g{i}", "description": str(value)[:300], "kind": kind(str(value))}
            for i, value in enumerate(plan.get("objectives", [])[:8], 1)]


def fact_schema(*, components: bool = False) -> dict:
    schema = {"type": "array", "maxItems": 24, "items": {
        "type": "object", "properties": {
            "statement": {"type": "string", "minLength": 1, "maxLength": 400},
            "premises": {"type": "array", "maxItems": 8, "items": {"type": "string", "maxLength": 160}},
            "goal_ids": {"type": "array", "maxItems": 8, "items": {"type": "string"}},
            "evidence_refs": {"type": "array", "minItems": 1, "maxItems": 4, "items": {
                "type": "object", "properties": {
                    "tag": {"type": "string", "pattern": "^E[1-9][0-9]*$"},
                    "quote": {"type": "string", "minLength": 8, "maxLength": 600},
                }, "required": ["tag", "quote"], "additionalProperties": False}},
        }, "required": ["statement", "premises", "goal_ids", "evidence_refs"],
        "additionalProperties": False}}
    if components:
        schema["items"]["properties"]["evidence_refs"]["items"]["properties"]["quote"]["minLength"] = 1
        schema["items"]["properties"]["component_ids"] = {
            "type": "array", "minItems": 1, "maxItems": 8, "items": {"type": "string"}}
        schema["items"]["required"].append("component_ids")
    return schema


def missing_fact_schema(pack: dict) -> dict:
    """Constrain additive repair to the missing questions, never the lesson."""
    facts = fact_schema(components=True)
    missing = sorted(set(pack.get("missing_component_ids", [])))
    properties = facts["items"]["properties"]
    properties["component_ids"]["items"]["enum"] = missing
    properties["goal_ids"]["items"]["enum"] = sorted({cid.split(".")[0] for cid in missing})
    properties["goal_ids"]["minItems"] = 1
    return {"type": "object", "properties": {"teaching_facts": facts},
            "required": ["teaching_facts"], "additionalProperties": False}


def component_coverage(goals: list[dict], facts: list[dict]) -> tuple[list[str], list[str]]:
    covered = {cid for fact in facts for cid in fact.get("component_ids", [])}
    missing_components, missing_goals = [], []
    for goal in goals:
        if goal["kind"] != "material":
            continue
        absent = [item["component_id"] for item in goal["components"] if item["component_id"] not in covered]
        missing_components.extend(absent)
        if absent:
            missing_goals.append(goal["goal_id"])
    return sorted(missing_components), sorted(missing_goals)


def build_pack(raw_facts: object, sources: list[dict], plan: dict) -> dict:
    goals = objectives(plan)
    component_mode = "query_plan" in plan
    if not component_mode and any(source.get("scope") == "web" for source in sources):
        raise ValueError("web_evidence_requires_component_contract")
    components = {item["component_id"]: (goal["goal_id"], item["role"])
                  for goal in goals if goal["kind"] == "material" for item in goal.get("components", [])}
    allowed_goals = {goal["goal_id"] for goal in goals}
    facts, issues = [], []
    if not goals:
        issues.append("missing_objectives")
    if not isinstance(raw_facts, list) or len(raw_facts) > 24:
        raw_facts = []
        issues.append("invalid_fact_list")
    for index, raw in enumerate(raw_facts):
        try:
            if not isinstance(raw, dict):
                raise ValueError("invalid_fact")
            statement = raw["statement"]
            premises, goal_ids, raw_refs = raw["premises"], raw["goal_ids"], raw["evidence_refs"]
            if (not isinstance(statement, str) or not 1 <= len(statement.strip()) <= 400
                    or re.search(r"【E\d+】|（《", statement)):
                raise ValueError("invalid_statement")
            if (not isinstance(premises, list) or len(premises) > 8
                    or any(not isinstance(p, str) or not p or len(p) > 160 for p in premises)):
                raise ValueError("invalid_premises")
            if (not isinstance(goal_ids, list) or not goal_ids or len(goal_ids) > 8
                    or any(not isinstance(g, str) or g not in allowed_goals for g in goal_ids)):
                raise ValueError("invalid_goal_ids")
            if component_mode:
                component_ids = raw.get("component_ids")
                if (not isinstance(component_ids, list) or not 1 <= len(component_ids) <= 8
                        or any(not isinstance(cid, str) or cid not in components for cid in component_ids)
                        or len(set(component_ids)) != len(component_ids)):
                    raise ValueError("invalid_component_ids")
                if set(goal_ids) != {components[cid][0] for cid in component_ids}:
                    raise ValueError("component_goal_binding_mismatch")
                if any(components[cid][1] == "premise" for cid in component_ids) and not premises:
                    raise ValueError("premise_component_without_premises")
            if not isinstance(raw_refs, list) or not 1 <= len(raw_refs) <= 4:
                raise ValueError("invalid_evidence_refs")
            base_statement = statement.strip()
            missing_premises = [premise for premise in premises if premise not in base_statement]
            if missing_premises:
                statement = "适用前提：" + "；".join(missing_premises) + "。" + base_statement
            refs, cited = [], []
            for ref in raw_refs:
                if not isinstance(ref, dict) or not re.fullmatch(r"E[1-9][0-9]*", str(ref.get("tag", ""))):
                    raise ValueError("invalid_evidence_ref")
                position = int(ref["tag"][1:]) - 1
                if not 0 <= position < len(sources):
                    raise ValueError("unknown_evidence_ref")
                source = sources[position]
                if source.get("scope") == "web" or source.get("web_snapshot"):
                    from services.web_retrieval import validate_web_source

                    validate_web_source(source)
                if component_mode and source.get("content_kind") in {"metadata", "heading", "directive"}:
                    raise ValueError("nonteaching_evidence_role")
                content, quote = source.get("content", ""), ref.get("quote")
                if not source.get("chunk_id") or not source.get("version") or not _EVIDENCE_LOCATOR.match(str(source.get("locator", ""))):
                    raise ValueError("unlocatable_evidence")
                whole_typed_block = (component_mode and isinstance(quote, str)
                    and source.get("content_kind") in {"paragraph", "code", "formula", "table", "caption"}
                    and quote.strip() == content.strip())
                if component_mode and ("quote_start" in ref or "quote_end" in ref):
                    start, end = ref.get("quote_start"), ref.get("quote_end")
                    span = ((start, end) if type(start) is int and type(end) is int
                            and 0 <= start < end <= len(content) and content[start:end] == quote
                            and _quote_span(quote, quote, min_chars=1 if whole_typed_block else 8) is not None else None)
                else:
                    span = _quote_span(content, quote, min_chars=1 if whole_typed_block else 8) if isinstance(quote, str) else None
                if span is None:
                    raise ValueError("noncontiguous_quote")
                refs.append({"tag": ref["tag"], "source_id": source.get("source_id"),
                             "chunk_id": str(source["chunk_id"]), "version": source["version"],
                             "locator": source["locator"], "title": source.get("title", "资料"),
                             "start": span[0], "end": span[1], "quote": content[span[0]:span[1]],
                             "content_sha256": hashlib.sha256(content.encode()).hexdigest()})
                if source.get("scope") == "web":
                    refs[-1].update(source_url=source["source_url"], web_snapshot=deepcopy(source["web_snapshot"]))
                cited.append(source)
            # Multiple independent spans stay separate in the contract. Joining
            # below is only for conservative symbol/number checks, not an excerpt.
            evidence = "\n".join(ref["quote"] for ref in refs)
            from services.source_claim_scope import example_scope_issues

            if example_scope_issues(statement, evidence):
                raise ValueError("example_scope_generalized")
            page_claims = {match.group(1) or match.group(2) for match in _PAGE_CLAIM.finditer(statement)}
            if page_claims and any(source.get("scope") == "web" for source in cited):
                raise ValueError("web_snapshot_is_not_page_location")
            pages = {ref["locator"].split(";", 1)[0].split(":", 1)[1] for ref in refs}
            if page_claims - pages:
                raise ValueError("wrong_page")
            numeric_claim, equivalences = statement, []
            if component_mode:
                from services.evidence_math import normalize_loop_ranges

                numeric_claim, equivalences = normalize_loop_ranges(statement,
                    [{**source, "selected_quote": ref["quote"]} for source, ref in zip(cited, refs, strict=True)], evidence)
            if (_unsupported_numbers(numeric_claim, [{"content": evidence}])
                    or _unsupported_index_formulas(numeric_claim, {"content": evidence})
                    or any(_missing_bound_assumptions(statement, source)
                           or _missing_list_runtime_assumption(statement, source)
                           or _missing_cut_safety_parts(statement, source["content"], evidence)
                           for source in cited)):
                raise ValueError("unsupported_numbers_formula_or_premise")
            if ((_THETA_CLAIM.search(statement) and not _THETA_CLAIM.search(evidence))
                    or (_OMEGA_CLAIM.search(statement) and not (_THETA_CLAIM.search(evidence) or _OMEGA_CLAIM.search(evidence)))
                    or (_BIG_O_CLAIM.search(statement) and not (_THETA_CLAIM.search(evidence) or _BIG_O_CLAIM.search(evidence)))):
                raise ValueError("unsupported_asymptotic_bound")
            if _BOUND_CLAIM.search(statement) and any(
                re.search(r"assuming\s+(?:G|the\s+graph)\s+is\s+connected", source["content"], re.I)
                for source in cited
            ) and not re.search(r"assuming\s+(?:G|the\s+graph)\s+is\s+connected", evidence, re.I):
                raise ValueError("missing_premise_in_quotes")
            fact = {"statement": statement.strip(), "base_statement": base_statement, "premises": premises,
                    "goal_ids": sorted(set(goal_ids)), "evidence_refs": refs,
                    "provenance_type": "material", "validation_status": "structure_checked",
                    "semantic_entailment_verified": False}
            if any(source.get("scope") == "web" for source in cited):
                fact["provenance_type"] = "web" if all(source.get("scope") == "web" for source in cited) else "mixed_sources"
            if component_mode:
                fact["component_ids"] = sorted(component_ids)
                if equivalences:
                    fact["evidence_transformations"] = equivalences
                identity = {**fact, "evidence_refs": [{k: v for k, v in ref.items() if k not in {"tag", "title"}} for ref in refs]}
                fact["fact_id"] = "F" + digest(identity)
            else:
                fact["fact_id"] = "F" + digest(fact)
            if not any(item["fact_id"] == fact["fact_id"] for item in facts):
                facts.append(fact)
        except (ValueError, KeyError, TypeError) as exc:
            issues.append(f"fact_{index}:{exc}")
    covered = {goal for fact in facts for goal in fact["goal_ids"]}
    policy = WEB_POLICY if component_mode and any(source.get("scope") == "web" for source in sources) else COMPONENT_POLICY
    result = {"schema_version": policy if component_mode else POLICY, "catalog_binding": citation_catalog_binding(sources),
            "goals": goals, "facts": facts, "missing_goal_ids": sorted(allowed_goals - covered),
            "issues": issues, "semantic_entailment_verified": False}
    if component_mode:
        missing_components, missing_goals = component_coverage(goals, facts)
        conflicts = sorted(set(plan.get("conflicting_component_ids", [])))
        if any(cid not in components for cid in conflicts):
            raise ValueError("unknown_conflicting_component")
        missing_components = sorted(set(missing_components) | set(conflicts))
        missing_goals = sorted(set(missing_goals) | {components[cid][0] for cid in conflicts})
        result.update({"query_plan": deepcopy(plan["query_plan"]), "missing_component_ids": missing_components,
                       "missing_goal_ids": missing_goals, "coverage_basis": "component_bindings_not_entailment",
                       "deferred_goal_ids": [goal["goal_id"] for goal in goals if goal["kind"] != "material"]})
        if conflicts:
            result["conflicting_component_ids"] = conflicts
    return result


def validate_pack(pack: dict, sources: list[dict]) -> dict:
    if pack.get("schema_version") not in READABLE_POLICIES or pack.get("catalog_binding") != citation_catalog_binding(sources):
        raise ValueError("stale_evidence_catalog")
    plan = {"objectives": [goal["description"] for goal in pack["goals"]]}
    component_mode = pack["schema_version"] in COMPONENT_POLICIES
    if component_mode:
        plan["query_plan"] = pack["query_plan"]
        plan["conflicting_component_ids"] = pack.get("conflicting_component_ids", [])
    rebuilt = build_pack([{"statement": fact["base_statement"], "premises": fact["premises"], "goal_ids": fact["goal_ids"],
        **({"component_ids": fact["component_ids"]} if component_mode else {}),
        "evidence_refs": [{"tag": ref["tag"], "quote": ref["quote"],
                           **({"quote_start": ref["start"], "quote_end": ref["end"]} if component_mode else {})}
                          for ref in fact["evidence_refs"]]
    } for fact in pack["facts"]], sources, plan)
    if (rebuilt["schema_version"] != pack["schema_version"] or rebuilt["issues"]
            or rebuilt["facts"] != pack["facts"] or rebuilt["goals"] != pack["goals"]):
        raise ValueError("changed_teaching_facts")
    if component_mode and any(rebuilt[key] != pack.get(key) for key in (
        "missing_component_ids", "missing_goal_ids", "coverage_basis", "deferred_goal_ids")):
        raise ValueError("changed_component_coverage")
    return rebuilt


def _gap_details(pack, missing_goals, missing_components):
    wanted = set(missing_components)
    questions = []
    for goal in pack["goals"]:
        if goal["goal_id"] not in missing_goals:
            continue
        components = [{"component_id": component["component_id"], "question": component["description"]}
                      for component in goal.get("components", []) if component["component_id"] in wanted]
        questions.extend(components or [{"component_id": goal["goal_id"], "question": goal["description"]}])
    return {"status": "missing_evidence", "unresolved_questions": questions,
            "missing_goal_ids": list(missing_goals), "missing_component_ids": list(missing_components)}


def _gap_frame(pack, missing_goals, missing_components, frame_id):
    details = _gap_details(pack, missing_goals, missing_components)
    return {"frame_id": frame_id, "title": "仍缺少证据的问题", "learning_goal": "明确尚未解决的教学问题",
            "narration": "当前证据不足以支持或保证以下问题的结论："
                         + "；".join(item["question"] for item in details["unresolved_questions"])
                         + "。这些问题仍未解决，请补充证据后再核验。",
            "visual_objects": [], "state_snapshot": {"evidence_status": "missing_evidence",
                "missing_goal_ids": list(missing_goals), "missing_component_ids": list(missing_components)},
            "animations": [], "interaction_hooks": [], "checks": []}


def _canonical_gap_frame(frame, pack):
    """Recognize exact server text only, never trust a marker on model claims."""
    if not isinstance(frame, dict) or not isinstance(frame.get("frame_id"), str):
        return False
    snapshot = frame.get("state_snapshot") or {}
    if not isinstance(snapshot, dict) or snapshot.get("evidence_status") != "missing_evidence":
        return False
    goals, components = snapshot.get("missing_goal_ids"), snapshot.get("missing_component_ids")
    if (not isinstance(goals, list) or not goals or not isinstance(components, list)
            or any(not isinstance(value, str) for value in goals + components)):
        return False
    known_goals = {goal["goal_id"] for goal in pack["goals"]}
    known_components = {item["component_id"] for goal in pack["goals"] for item in goal.get("components", [])}
    return (set(goals) <= known_goals and set(components) <= known_components
            and frame == _gap_frame(pack, goals, components, frame["frame_id"]))


def apply_pack(dsl: dict, pack: dict, sources: list[dict], *, render: bool = False) -> dict:
    """Compose fixed supported facts; never certify model-written paraphrases."""
    validated = validate_pack(pack, sources)
    facts = {fact["fact_id"]: fact for fact in validated["facts"]}
    result = deepcopy(dsl)
    accepted, rejected, used = [], [], set()
    previous_rejected = (result.get("citation_audit") or {}).get("rejected_frame_ids", [])
    if not isinstance(previous_rejected, list):
        previous_rejected = []
    previous_rejected = {fid for fid in previous_rejected[:12] if isinstance(fid, str) and len(fid) <= 100}
    for frame in result.get("frames", []):
        if _canonical_gap_frame(frame, validated):
            continue  # Recompute gaps from actual delivered facts below.
        ids = frame.get("fact_ids") if isinstance(frame, dict) else None
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 8
                or any(not isinstance(fid, str) or fid not in facts for fid in ids)
                or len(set(ids)) != len(ids)):
            rejected.append(str(frame.get("frame_id", "unknown")) if isinstance(frame, dict) else "invalid")
            continue
        sentences, refs = [], []
        for fid in ids:
            fact = facts[fid]
            labels = list(dict.fromkeys(f"《{ref['title']}》{ref['locator'].split(';')[0]}" for ref in fact["evidence_refs"]))
            suffix = "（" + "；".join(labels) + "）" if render else "".join(
                f"【{tag}】" for tag in dict.fromkeys(ref["tag"] for ref in fact["evidence_refs"]))
            sentences.append(fact["statement"].rstrip("。") + suffix + "。")
            refs.extend(fact["evidence_refs"])
        frame["narration"] = "".join(sentences)
        frame["fact_ids"] = ids
        frame["citation_refs"] = [{key: ref[key] for key in ("source_id", "chunk_id", "version", "locator")} for ref in refs]
        frame["sentence_citation_refs"] = [{"sentence": i, "fact_id": fid,
                                             "claim": facts[fid]["statement"],
                                             "evidence_refs": facts[fid]["evidence_refs"]} for i, fid in enumerate(ids, 1)]
        compilation = result.get("algorithm_trace_compilation") or result.get("sorting_trace_compilation") or {}
        if compilation.get("applied") and not compilation.get("issues"):
            for visual in frame.get("visual_objects", []):
                if isinstance(visual, dict) and visual.get("type") == "graph" and visual.get("graph_role", "primary") == "primary":
                    visual["label"] = "教学构造图（无向）" if visual.get("directed") is False else "教学构造图（有向）"
            frame["example_provenance"] = {
                "provenance_type": "simulated_example", "label": "教学构造例子，非课件原始例子",
                "algorithm": compilation.get("algorithm"),
                "simulator_version": compilation.get("compiler_version", "algorithm-trace-v1"),
                **({"implementation_variant": compilation["variant"]} if compilation.get("variant") else {}),
                "state_sha256": digest(frame.get("state_snapshot", {})), "rule_fact_ids": ids,
                "material_example_claimed": False,
            }
        accepted.append(frame)
        used.update(ids)
    # Rechecking the already-filtered artifact cannot erase the reasons why
    # frames disappeared. A genuinely repaired frame may supersede its own
    # old rejection only after its fact IDs pass validation again.
    accepted_ids = {frame.get("frame_id") for frame in accepted}
    rejected = sorted((previous_rejected - accepted_ids) | set(rejected))
    delivered_goals = {goal for fid in used for goal in facts[fid]["goal_ids"]}
    component_mode = validated["schema_version"] in COMPONENT_POLICIES
    if component_mode:
        missing_components, missing_material_goals = component_coverage(validated["goals"], [facts[fid] for fid in used])
        missing_components = sorted(set(missing_components) | set(validated.get("conflicting_component_ids", [])))
        missing_material_goals = sorted(set(missing_material_goals) | {cid.split(".")[0] for cid in missing_components})
        delivered_goals = {goal["goal_id"] for goal in validated["goals"]
                           if goal["kind"] == "material" and goal["goal_id"] not in missing_material_goals}
    compilation = result.get("algorithm_trace_compilation") or result.get("sorting_trace_compilation") or {}
    compiled_ids = compilation.get("compiled_frame_ids")
    execution_frames = ([frame for frame in accepted if frame.get("frame_id") in compiled_ids]
                        if isinstance(compiled_ids, list) else accepted)
    snapshot = execution_frames[-1].get("state_snapshot", {}) if execution_frames else {}
    terminal = bool(accepted and compilation.get("applied") and not compilation.get("issues")
                    and (snapshot.get("phase") == "summary" or (
                        compilation.get("algorithm") == "bubble_sort" and isinstance(snapshot.get("array"), list)
                        and snapshot.get("sorted_suffix", 0) >= len(snapshot["array"]))))
    if terminal:
        delivered_goals.update(goal["goal_id"] for goal in validated["goals"]
                               if goal["kind"] in {"simulation", "example_provenance"})
    missing = sorted({goal["goal_id"] for goal in validated["goals"]} - delivered_goals)
    complete = bool(accepted and validated["goals"] and not missing and not rejected
                    and not result.get("generation_stop_reason"))
    result.update({"frames": accepted, "teaching_evidence_pack": validated,
                   "citation_policy_version": validated["schema_version"],
                   "teaching_plan": {"status": "complete" if complete else "incomplete",
                                     "coverage_basis": "component_bindings_not_entailment" if component_mode else "goal_id_binding_only",
                                     "objectives": validated["goals"],
                                     "facts": [fact for fact in validated["facts"] if fact["fact_id"] in used],
                                     "missing_goal_ids": missing},
                   "citation_audit": {"status": "structure_checked" if complete else "incomplete",
                                      "rendered": render, "rejected_frame_ids": rejected,
                                      "missing_goal_ids": missing, "semantic_entailment_verified": False}})
    if component_mode:
        result["teaching_plan"]["missing_component_ids"] = missing_components
        result["citation_audit"]["missing_component_ids"] = missing_components
    if result.get("generation_stop_reason"):
        result["citation_audit"]["issue_codes"] = ["generation_stopped_partial_facts_only"]
    result.pop("evidence_gaps", None)
    if missing:
        missing_components = result["teaching_plan"].get("missing_component_ids", [])
        result["evidence_gaps"] = _gap_details(validated, missing, missing_components)
        gap_id, suffix = "evidence_gap", 1
        while gap_id in accepted_ids:
            suffix += 1
            gap_id = f"evidence_gap_{suffix}"
        accepted.append(_gap_frame(validated, missing, missing_components, gap_id))
    result["artifact_version"] = digest({"frames": accepted, "pack": validated})[:16]
    return result


def ensure_exportable(dsl: dict, *, allow_draft: bool = False) -> None:
    """Reject incomplete/stale strict artifacts at the final dependency boundary."""
    if dsl.get("delivery_status") == "draft_pending_review":
        if not allow_draft:
            raise ValueError("草稿只能通过带标识的草稿导出入口制作")
        from services.draft_delivery import verify_draft_snapshot

        verify_draft_snapshot(dsl)
    if dsl.get("generation_stop_reason"):
        raise ValueError("生成已停止，保留事实仅供检查，不能作为完整交付导出")
    strict = (dsl.get("constraints") or {}).get("knowledge_scope") == "selected_materials"
    if not strict and "teaching_evidence_pack" not in dsl:
        return
    status = (dsl.get("citation_audit") or {}).get("status")
    if status not in {"structure_checked", "locator_checked_not_semantically_verified"}:
        raise ValueError("资料证据未完成核验，请补充缺失目标或重新生成后导出")
    if "visual_evidence_policy" in dsl:
        from services.visual_evidence import require_valid_visual_audit

        require_valid_visual_audit(dsl)
    if dsl.get("teaching_evidence_pack"):
        checked = apply_pack(dsl, dsl["teaching_evidence_pack"], (dsl.get("knowledge_graph") or {}).get("sources", []),
                             render=bool((dsl.get("citation_audit") or {}).get("rendered")))
        if checked["citation_audit"]["status"] != "structure_checked" or checked["frames"] != dsl.get("frames"):
            raise ValueError("教学事实或引用已过期，请重新核验")
    else:
        from services.material_citations import SUPPORT_POLICY, check_material_citations

        sources = (dsl.get("knowledge_graph") or {}).get("sources", [])
        if not sources:
            raise ValueError("资料证据缺失")
        # Rendered legacy text is not machine-recheckable; retain the immutable
        # sentence proof only when it still matches the current narration.
        if (dsl.get("citation_audit") or {}).get("rendered"):
            from services.material_citations import _source_label

            for frame in dsl.get("frames", []):
                claims = frame.get("sentence_citation_refs")
                if not isinstance(claims, list) or not claims:
                    raise ValueError("历史渲染引用缺少可核验句证据，请重新生成")
                for proof in claims:
                    source = next((item for item in sources if str(item.get("chunk_id")) == proof.get("chunk_id")), None)
                    if (source is None or proof.get("version") != source.get("version")
                            or proof.get("content_sha256") != hashlib.sha256(str(source.get("content", "")).encode()).hexdigest()
                            or _quote_span(str(source.get("content", "")), proof.get("quote", "")) is None
                            or proof.get("claim", "").rstrip("。！？!?；;") not in frame.get("narration", "")
                            or _source_label(source) not in frame.get("narration", "")):
                        raise ValueError("历史引用已过期，请重新核验")
        else:
            _, issues = check_material_citations(dsl, sources, require_support=dsl.get("citation_policy_version") == SUPPORT_POLICY)
            if issues:
                raise ValueError("资料引用无法核验")


def is_evidence_refusal(dsl: dict) -> bool:
    """A refusal remains blocking; do not grade it as a generated lesson."""
    audit = dsl.get("citation_audit") or {}
    return (audit.get("status") == "unverified" and "no_accepted_facts" in audit.get("issue_codes", [])
            and (dsl.get("evidence_gaps") or {}).get("status") == "no_accepted_facts")


def partial_pack_dsl(pack: dict, sources: list[dict], *, topic: str, project_id: str, reason: str,
                     constraints: dict | None = None) -> dict:
    """Expose retained facts for review without further model requests or video."""
    if not pack["facts"]:
        # A completed evidence assessment can reject every draft fact. Deliver
        # an explicit, non-exportable gap report rather than an empty lesson.
        # Validate before displaying even the plan-bound gap diagnostics.
        validated = validate_pack(pack, sources)
        from services.material_citations import citation_refusal

        gaps = [{"component_id": component["component_id"], "question": component["description"]}
                for goal in validated["goals"] for component in goal.get("components", [])]
        questions = [item["question"] for item in gaps] or [goal["description"] for goal in validated["goals"]]
        result = citation_refusal({"schema_version": "1.0", "project_id": project_id, "topic": topic,
            "constraints": constraints if constraints is not None else {"knowledge_scope": "selected_materials"},
            "teaching_plan": {"status": "incomplete", "objectives": validated["goals"], "facts": [],
                "missing_goal_ids": validated["missing_goal_ids"],
                "missing_component_ids": validated.get("missing_component_ids", [])}},
            sources, ["no_accepted_facts"])
        result["generation_stop_reason"] = reason
        result["evidence_gaps"] = {"status": "no_accepted_facts", "unresolved_questions": gaps,
                                   "missing_goal_ids": validated["missing_goal_ids"]}
        frame = result["frames"][0]
        frame["title"] = "证据不足，暂不能作答"
        frame["narration"] = ("当前检索及复核未得到可引用的事实，不能据此支持或保证所请求的结论。"
                              + ("仍需核验的问题：" + "；".join(questions) + "。" if questions else "请补充可核验的资料。"))
        return result
    facts = pack["facts"]
    frames = [{"frame_id": f"partial_{start // 8 + 1}", "title": "已保留的资料事实（任务未完成）",
               "fact_ids": [fact["fact_id"] for fact in facts[start:start + 8]], "visual_objects": [],
               "state_snapshot": {}, "animations": [], "interaction_hooks": [], "checks": []}
              for start in range(0, len(facts), 8)]
    dsl = apply_pack({"schema_version": "1.0", "project_id": project_id, "topic": topic,
                     "constraints": constraints if constraints is not None else {"knowledge_scope": "selected_materials"},
                     "knowledge_graph": {"sources": sources}, "frames": frames, "assets": [], "parameters": []},
                    pack, sources)
    dsl["generation_stop_reason"] = reason
    dsl["teaching_plan"]["status"] = "incomplete"
    dsl["citation_audit"]["status"] = "incomplete"
    dsl["citation_audit"]["issue_codes"] = ["generation_stopped_partial_facts_only"]
    return dsl
