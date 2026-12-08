"""At most two focused retrievals and one additive fact repair."""

from __future__ import annotations

import re
from copy import deepcopy

from config import get_settings
from services.evidence_review import apply_advisory_review
from services.evidence_revision import (
    merge_evidence_catalog,
    raw_facts_for_catalog,
    source_identity,
)
from services.material_citations import _unsupported_index_formulas
from services.query_plan import gap_query_plan
from services.teaching_evidence import build_pack


def _repair_feedback(draft, raw_facts, receipts, current):
    """Bounded rejected claims, without stale E tags or unverified proof refs."""
    rejected = []
    for issue in draft.get("issues", [])[:24]:
        match = re.fullmatch(r"fact_(\d+):([a-z_]+)", issue)
        if match is None or int(match[1]) >= len(raw_facts):
            continue
        raw = raw_facts[int(match[1])]
        if not isinstance(raw, dict):
            continue
        statement = raw.get("statement")
        rejected.append({"statement": statement[:800] if isinstance(statement, str) else "",
                         "reason_code": match[2], "origin": "structural_validation"})
        if match[2] == "unsupported_numbers_formula_or_premise" and isinstance(statement, str):
            quotes = " ".join(ref.get("quote", "") for ref in raw.get("evidence_refs", [])
                              if isinstance(ref, dict) and isinstance(ref.get("quote"), str))
            unmatched = _unsupported_index_formulas(statement, {"content": quotes})
            compact_quote = re.sub(r"\s+", "", quotes).casefold()
            for expression in re.findall(r"(?<![A-Za-z0-9_])[A-Za-z_]\w*\s*[+-]\s*\d+(?![A-Za-z0-9_])", statement):
                compact = re.sub(r"\s+", "", expression).casefold()
                if compact not in compact_quote:
                    unmatched.add(compact)
            formulas = sorted(unmatched)
            if formulas:
                rejected[-1]["unmatched_index_formulas"] = [formula[:80] for formula in formulas[:8]]
    statements = {fact["fact_id"]: fact["statement"] for fact in draft.get("facts", [])}
    for receipt in receipts[:2]:
        code_issues = receipt.get("code_binding_issues", {})
        excluded = set(receipt.get("rejected_fact_ids", []))
        for row in receipt.get("reviews", [])[:24]:
            if row.get("fact_id") in excluded:
                if codes := code_issues.get(row["fact_id"]):
                    rejected.extend({"statement": statements.get(row["fact_id"], ""),
                                     "reason_code": code, "origin": "code_citation_check"} for code in codes)
                    continue
                rejected.append({"statement": statements.get(row["fact_id"], ""),
                                 "reason_code": "advisory_review_rejected", "reason": row.get("reason", ""),
                                 "origin": "advisory_review"})
    return {"schema_version": "fact-repair-feedback-v1", "rejected_candidates": rejected,
            "initial_catalog_binding": draft["catalog_binding"], "current_catalog_binding": current["catalog_binding"],
            "use": "diagnostics_only_not_accepted_facts"}


async def revise_facts_bounded(topic, plan, retrieval, raw_facts, *, retrieve, repair, review, retrieve_gaps=None,
                               preserve_failure_status=False, retrieval_limit=2):
    if type(retrieval_limit) is not int or not 0 <= retrieval_limit <= 2:
        raise ValueError("invalid_fact_retrieval_limit")
    plan = deepcopy(plan)
    sources = list(retrieval["sources"])
    draft = build_pack(raw_facts, sources, plan)
    trace = {"schema_version": "fact-revision-v1", "retrieval_limit": retrieval_limit, "repair_limit": 1,
        "retrieval_attempts": 0, "repair_attempts": 0, "review_attempts": 0, "drafts": [],
        "retrievals": [], "reviews": [], "semantic_entailment_verified": False, "release_authority": False}
    trace["drafts"].append({"phase": "initial", "raw_facts": deepcopy(raw_facts), "pack": deepcopy(draft)})
    pack = build_pack([], sources, plan)

    async def reviewed(candidate):
        if not candidate["facts"]:
            return candidate
        trace["review_attempts"] += 1
        response = await review(candidate, sources)
        accepted, receipt = apply_advisory_review(candidate, sources, response, plan)
        trace["reviews"].append(receipt)
        return accepted

    def finish(reason):
        from services.retrieval_diagnostics import trace_chunk

        trace["stop_reason"] = reason
        trace["missing_component_ids"] = pack["missing_component_ids"]
        trace["retained_fact_ids"] = [fact["fact_id"] for fact in pack["facts"]]
        result = {**retrieval, "sources": sources, "context_chars": sum(len(source["content"]) for source in sources),
                  "fact_revision": trace, "semantic_coverage_verified": False}
        if sources and (not preserve_failure_status or retrieval.get("status") in {"ok", "no_evidence"}):
            result["initial_status"] = retrieval.get("status")
            result["status"] = "ok"
        result["trace"] = {**retrieval.get("trace", {}), "initial_expanded_context": retrieval.get("trace", {}).get("expanded_context"),
                           "expanded_context": [trace_chunk(source) for source in sources]}
        return pack, result

    def failure(error, stage):
        nonlocal retrieval
        reason = "budget_exceeded" if getattr(error, "code", None) == "budget_exceeded" else f"{stage}_error"
        if preserve_failure_status:
            retrieval = {**retrieval, "status": "budget_exceeded" if reason == "budget_exceeded" else "unavailable"}
        trace["error_type"] = type(error).__name__
        return finish(reason)

    try:
        pack = await reviewed(draft)
    except Exception as error:
        return failure(error, "initial_review")
    if not pack["missing_component_ids"]:
        return finish("material_components_present_not_independently_verified")

    seen = {source_identity(source) for source in sources}
    for round_no in range(1, retrieval_limit + 1):
        focused_plan, focus = gap_query_plan(plan["query_plan"], topic, pack["missing_component_ids"], round_no=round_no)
        trace["retrieval_attempts"] += 1
        try:
            additional = (await retrieve_gaps(focused_plan, focus, pack["missing_component_ids"], sources)
                          if retrieve_gaps is not None else await retrieve(focused_plan, focus))
        except Exception as error:
            return failure(error, "retrieval")
        event = {"round": round_no, "focus_goal_ids": focus, "query_plan": focused_plan,
                 "status": additional.get("status"), "trace": additional.get("trace")}
        for key in ("web_retrieval", "gap_assessment"):
            if key in additional:
                event[key] = additional[key]
        trace["retrievals"].append(event)
        if additional.get("status") == "budget_exceeded":
            if preserve_failure_status:
                retrieval = {**retrieval, "status": "budget_exceeded"}
            return finish("budget_exceeded")
        if additional.get("status") == "unavailable":
            if preserve_failure_status:
                retrieval = {**retrieval, "status": "unavailable"}
            trace["retrieval_error_type"] = additional.get("error_type")
            return finish("retrieval_unavailable")
        try:
            # Accepted references are immutable. Give the focused repair its
            # own bounded context instead of letting protected old excerpts
            # consume every slot intended for the missing component.
            context_limit = get_settings().retrieval_context_max_chars
            protected = {(ref["source_id"], ref["chunk_id"], ref["version"])
                         for fact in pack["facts"] for ref in fact["evidence_refs"]}
            protected_chars = sum(len(row["content"]) for row in sources if source_identity(row) in protected)
            repair_limit = context_limit + protected_chars if protected_chars <= context_limit else context_limit
            merged, merge_trace = merge_evidence_catalog(pack, sources, additional.get("sources", []),
                                                         max_chars=repair_limit)
            merge_trace["repair_context_limit"] = repair_limit
            event["merge"] = merge_trace
            if merge_trace["status"] != "ok":
                return finish(merge_trace["status"])
            novel = {source_identity(source) for source in merged} - seen
            plan["conflicting_component_ids"] = sorted(set(plan.get("conflicting_component_ids", []))
                | set(additional.get("conflicting_component_ids", [])))
            pack = build_pack(raw_facts_for_catalog(pack, merged), merged, plan)
            sources = merged
            seen.update(source_identity(source) for source in additional.get("sources", []))
            if not novel:
                trace["retrieval_stop_reason"] = "no_new_evidence"
                break
        except Exception as error:
            return failure(error, "evidence_merge")

    trace["repair_attempts"] = 1
    try:
        feedback = _repair_feedback(draft, raw_facts, trace["reviews"], pack)
        trace["repair_feedback"] = deepcopy(feedback)
        # Callback contract remains two arguments. Diagnostics live only in
        # its private input, not the accepted pack or source proof catalog.
        repair_input = {**deepcopy(pack), "repair_feedback": feedback}
        repaired_raw = await repair(repair_input, sources)
        candidate = build_pack(repaired_raw, sources, plan)
        trace["drafts"].append({"phase": "repair", "raw_facts": deepcopy(repaired_raw), "pack": deepcopy(candidate)})
        old_ids = {fact["fact_id"] for fact in pack["facts"]}
        missing = set(pack["missing_component_ids"])
        # Repair can fill gaps without spending a review on rephrased facts
        # whose components were already accepted.
        new_facts = [item for item, fact in zip(raw_facts_for_catalog(candidate, sources), candidate["facts"], strict=True)
                     if fact["fact_id"] not in old_ids and missing.intersection(fact["component_ids"])]
        if not new_facts:
            return finish("no_new_valid_facts")
        candidate = await reviewed(build_pack(new_facts, sources, plan))
        additions = [item for item, fact in zip(raw_facts_for_catalog(candidate, sources), candidate["facts"], strict=True)
                     if fact["fact_id"] not in old_ids and missing.intersection(fact["component_ids"])]
        existing = raw_facts_for_catalog(pack, sources)
        capacity = 24 - len(existing)
        trace["fact_budget_excluded_count"] = max(0, len(additions) - capacity)
        combined = build_pack([*existing, *additions[:capacity]], sources, plan)
        if combined["issues"] or not old_ids <= {fact["fact_id"] for fact in combined["facts"]}:
            return finish("repair_would_lose_protected_facts")
        pack = combined
    except Exception as error:
        return failure(error, "repair")
    return finish("material_components_present_not_independently_verified" if not pack["missing_component_ids"]
                  else "missing_components_after_repair")
