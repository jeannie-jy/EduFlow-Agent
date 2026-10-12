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
_EVIDENCE_LOCATOR = re.compile(r"^(?:page|slide|section):[1-9][0-9]*(?:;|$)")


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def finish_teaching_trace(dsl: dict) -> dict:
    """A complete lesson ends at the simulator's terminal state, never a model estimate."""
    result = deepcopy(dsl)
    frames = result.get("frames", [])
    if len(frames) >= 2 and re.search(r"Dijkstra|BFS|广度优先", str(result.get("topic", "")), re.I):
        last = frames[-1]
        last["state_snapshot"] = {"phase": "summary"}
        last["title"] = "推演完成（教学构造例子）"
    return result


def complete_fact_selection(dsl: dict, pack: dict) -> dict:
    """Place omitted goal facts from the SAME pack; never add a new assertion."""
    result = deepcopy(dsl)
    frames = [frame for frame in result.get("frames", []) if isinstance(frame, dict)
              and isinstance(frame.get("fact_ids"), list) and len(frame["fact_ids"]) < 8]
    facts = {fact["fact_id"]: fact for fact in pack["facts"]}
    selected = {fid for frame in result.get("frames", []) for fid in frame.get("fact_ids", []) if fid in facts}
    delivered = {goal for fid in selected for goal in facts[fid]["goal_ids"]}
    for goal in pack["goals"]:
        if goal["kind"] != "material" or goal["goal_id"] in delivered or not frames:
            continue
        available = next((fact for fact in pack["facts"] if goal["goal_id"] in fact["goal_ids"]), None)
        if available:
            target = min(frames, key=lambda frame: len(frame["fact_ids"]))
            target["fact_ids"].append(available["fact_id"])
            delivered.update(available["goal_ids"])
            frames = [frame for frame in frames if len(frame["fact_ids"]) < 8]
    return result


def objectives(plan: dict) -> list[dict]:
    def kind(value):
        if re.search(r"自建.*(?:例子|示例)|教学构造.*(?:例子|示例)", value):
            return "example_provenance"
        if re.search(r"手动推演|对给定.*(?:执行|运行)|模拟运行|给定.*推演|推演.*(?:给定|数组|小图)", value):
            return "simulation"
        return "material"

    return [{"goal_id": f"g{i}", "description": str(value)[:300], "kind": kind(str(value))}
            for i, value in enumerate(plan.get("objectives", [])[:8], 1)]


def fact_schema() -> dict:
    return {"type": "array", "maxItems": 24, "items": {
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


def build_pack(raw_facts: object, sources: list[dict], plan: dict) -> dict:
    goals = objectives(plan)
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
                content, quote = source.get("content", ""), ref.get("quote")
                if not source.get("chunk_id") or not source.get("version") or not _EVIDENCE_LOCATOR.match(str(source.get("locator", ""))):
                    raise ValueError("unlocatable_evidence")
                span = _quote_span(content, quote) if isinstance(quote, str) else None
                if span is None:
                    raise ValueError("noncontiguous_quote")
                refs.append({"tag": ref["tag"], "source_id": source.get("source_id"),
                             "chunk_id": str(source["chunk_id"]), "version": source["version"],
                             "locator": source["locator"], "title": source.get("title", "资料"),
                             "start": span[0], "end": span[1], "quote": content[span[0]:span[1]],
                             "content_sha256": hashlib.sha256(content.encode()).hexdigest()})
                cited.append(source)
            # Multiple independent spans stay separate in the contract. Joining
            # below is only for conservative symbol/number checks, not an excerpt.
            evidence = "\n".join(ref["quote"] for ref in refs)
            page_claims = {match.group(1) or match.group(2) for match in _PAGE_CLAIM.finditer(statement)}
            pages = {ref["locator"].split(";", 1)[0].split(":", 1)[1] for ref in refs}
            if page_claims - pages:
                raise ValueError("wrong_page")
            if (_unsupported_numbers(statement, [{"content": evidence}])
                    or _unsupported_index_formulas(statement, {"content": evidence})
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
            fact["fact_id"] = "F" + digest(fact)
            if not any(item["fact_id"] == fact["fact_id"] for item in facts):
                facts.append(fact)
        except (ValueError, KeyError, TypeError) as exc:
            issues.append(f"fact_{index}:{exc}")
    covered = {goal for fact in facts for goal in fact["goal_ids"]}
    return {"schema_version": POLICY, "catalog_binding": citation_catalog_binding(sources),
            "goals": goals, "facts": facts, "missing_goal_ids": sorted(allowed_goals - covered),
            "issues": issues, "semantic_entailment_verified": False}


def validate_pack(pack: dict, sources: list[dict]) -> dict:
    if pack.get("schema_version") != POLICY or pack.get("catalog_binding") != citation_catalog_binding(sources):
        raise ValueError("stale_evidence_catalog")
    plan = {"objectives": [goal["description"] for goal in pack["goals"]]}
    rebuilt = build_pack([{"statement": fact["base_statement"], "premises": fact["premises"], "goal_ids": fact["goal_ids"],
        "evidence_refs": [{"tag": ref["tag"], "quote": ref["quote"]} for ref in fact["evidence_refs"]]
    } for fact in pack["facts"]], sources, plan)
    if rebuilt["issues"] or rebuilt["facts"] != pack["facts"] or rebuilt["goals"] != pack["goals"]:
        raise ValueError("changed_teaching_facts")
    return rebuilt


def apply_pack(dsl: dict, pack: dict, sources: list[dict], *, render: bool = False) -> dict:
    """Compose fixed supported facts; never certify model-written paraphrases."""
    validated = validate_pack(pack, sources)
    facts = {fact["fact_id"]: fact for fact in validated["facts"]}
    result = deepcopy(dsl)
    accepted, rejected, used = [], [], set()
    for frame in result.get("frames", []):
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
                "algorithm": compilation.get("algorithm"), "simulator_version": "algorithm-trace-v1",
                "state_sha256": digest(frame.get("state_snapshot", {})), "rule_fact_ids": ids,
                "material_example_claimed": False,
            }
        accepted.append(frame)
        used.update(ids)
    delivered_goals = {goal for fid in used for goal in facts[fid]["goal_ids"]}
    compilation = result.get("algorithm_trace_compilation") or result.get("sorting_trace_compilation") or {}
    snapshot = accepted[-1].get("state_snapshot", {}) if accepted else {}
    terminal = bool(accepted and compilation.get("applied") and not compilation.get("issues")
                    and (snapshot.get("phase") == "summary" or (
                        compilation.get("algorithm") == "bubble_sort" and isinstance(snapshot.get("array"), list)
                        and snapshot.get("sorted_suffix", 0) >= len(snapshot["array"]))))
    if terminal:
        delivered_goals.update(goal["goal_id"] for goal in validated["goals"]
                               if goal["kind"] in {"simulation", "example_provenance"})
    missing = sorted({goal["goal_id"] for goal in validated["goals"]} - delivered_goals)
    complete = bool(accepted and validated["goals"] and not missing and not rejected)
    result.update({"frames": accepted, "teaching_evidence_pack": validated,
                   "citation_policy_version": POLICY,
                   "teaching_plan": {"status": "complete" if complete else "incomplete",
                                     "coverage_basis": "goal_id_binding_only",
                                     "objectives": validated["goals"],
                                     "facts": [fact for fact in validated["facts"] if fact["fact_id"] in used],
                                     "missing_goal_ids": missing},
                   "citation_audit": {"status": "structure_checked" if complete else "incomplete",
                                      "rendered": render, "rejected_frame_ids": rejected,
                                      "missing_goal_ids": missing, "semantic_entailment_verified": False}})
    result["artifact_version"] = digest({"frames": accepted, "pack": validated})[:16]
    return result


def ensure_exportable(dsl: dict) -> None:
    """Reject incomplete/stale strict artifacts at the final dependency boundary."""
    strict = (dsl.get("constraints") or {}).get("knowledge_scope") == "selected_materials"
    if not strict and "teaching_evidence_pack" not in dsl:
        return
    status = (dsl.get("citation_audit") or {}).get("status")
    if status not in {"structure_checked", "locator_checked_not_semantically_verified"}:
        raise ValueError("资料证据未完成核验，请补充缺失目标或重新生成后导出")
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
