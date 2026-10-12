"""Locate retrieval losses without mistaking page hits for semantic support."""

from __future__ import annotations

from collections import defaultdict


def _hit(fact: dict, chunks: list[dict]) -> bool:
    locations = {str(chunk.get("locator", "")).split(";", 1)[0] for chunk in chunks}
    return all(bool(locations & set(group)) for group in fact["evidence_groups"])


def diagnose(manifest: dict, runs: dict) -> dict:
    totals = defaultdict(int)
    breakdown = defaultdict(lambda: defaultdict(int))
    cases, failures = [], []
    for case in manifest["cases"]:
        if case["kind"] != "positive":
            continue
        run = runs.get(case["case_id"], {})
        retrieval = run.get("retrieval", {})
        trace = retrieval.get("trace", {})
        ranked = trace.get("ranked_chunks")
        context = trace.get("expanded_context", retrieval.get("sources", []))
        candidates = trace.get("candidate_chunks")
        basis = "ranked_chunks" if ranked is not None else "legacy_final_context"
        ranking = ranked if ranked is not None else context
        top5_observed = trace.get("ranking_unit") != "per_goal_top5"
        if not top5_observed:
            basis = "per_goal_protocol_unscored"
        result = {"case_id": case["case_id"], "ranking_basis": basis, "candidate_observed": candidates is not None,
                  "required": len(case["required_facts"]), "top5": 0 if top5_observed else None, "context": 0,
                  "candidate": 0 if candidates is not None else None,
                  "elapsed_ms": trace.get("elapsed_ms")}
        group = f"{case['topic']}/{case.get('task_role', 'unspecified')}"
        for fact in case["required_facts"]:
            totals["required"] += 1
            breakdown[group]["required"] += 1
            top_hit, context_hit = _hit(fact, ranking[:5]) if top5_observed else None, _hit(fact, context)
            candidate_hit = _hit(fact, candidates) if candidates is not None else None
            if top5_observed:
                result["top5"] += top_hit
                totals["top5_observed_facts"] += 1
            result["context"] += context_hit
            for key, value in (("top5", top_hit), ("context", context_hit)):
                if value is None:
                    continue
                totals[key] += value
                breakdown[group][key] += value
            if candidates is not None:
                result["candidate"] += candidate_hit
                totals["candidate_observed_facts"] += 1
                totals["candidate_hits"] += candidate_hit
            if not context_hit:
                if candidate_hit is False:
                    stage = "candidate_retrieval"
                elif candidate_hit and not _hit(fact, ranking):
                    stage = "removed_before_ranking"
                elif _hit(fact, ranking):
                    stage = "context_packing"
                else:
                    stage = "unknown_retrieval_or_packing"
            elif top_hit is None:
                stage = "ranking_protocol_unknown"
            elif not top_hit:
                stage = "outside_top5"
            else:
                stage = None
            if stage:
                failures.append({"case_id": case["case_id"], "gold_fact_id": fact["gold_fact_id"], "stage": stage})
        cases.append(result)
    required = totals["required"]
    return {"schema_version": "retrieval-stage-diagnosis-v1", "measurement": "locator_hit_not_entailment",
            "formal_acceptance_passed": False, "model_calls": 0, "counts": dict(totals),
            "candidate_locator_recall": (totals["candidate_hits"] / required
                                         if required and totals["candidate_observed_facts"] == required else None),
            "top5_locator_recall": totals["top5"] / required if required and totals["top5_observed_facts"] == required else None,
            "context_locator_recall": totals["context"] / required if required else None,
            "topic_role_breakdown": {key: dict(value) for key, value in breakdown.items()},
            "cases": cases, "failures": failures}
