"""One offline entrypoint for frozen teaching-RAG preflight, scoring and comparison.

No model calls. Reviews are source-aware human/assistant annotations, never an
automatic entailment verdict. Missing evidence fails acceptance explicitly.
"""

from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

from services.teaching_evidence import digest

TOPICS = {"bubble_sort", "bfs", "dijkstra"}


def preflight(manifest: dict, documents: dict | None = None) -> dict:
    if manifest.get("schema_version") == "teaching-rag-bench-v2":
        from evals.runners.teaching_rag_v2 import preflight as preflight_v2

        return preflight_v2(manifest, documents)
    issues = []
    sources, cases = manifest.get("sources", []), manifest.get("cases", [])
    if manifest.get("schema_version") != "teaching-rag-bench-v1":
        issues.append("invalid_manifest_version")
    ids = [case.get("case_id") for case in cases]
    if len(set(ids)) != len(ids) or any(not isinstance(value, str) or not value for value in ids):
        issues.append("invalid_or_duplicate_case_ids")
    positive = [case for case in cases if case.get("kind") == "positive"]
    negative = [case for case in cases if case.get("kind") == "boundary"]
    if len(positive) != 30 or len(negative) != 10 or len(cases) != 40:
        issues.append("require_30_positive_and_10_boundary_cases")
    if {case.get("topic") for case in positive} != TOPICS:
        issues.append("three_topics_required")
    source_ids = [source.get("source_id") for source in sources]
    sha_set = {source.get("sha256") for source in sources}
    if len(set(source_ids)) != len(source_ids):
        issues.append("duplicate_source_ids")
    if len(sha_set) < 5 or any(not isinstance(sha, str) or len(sha) != 64 for sha in sha_set):
        issues.append("at_least_five_distinct_sources_required")
    used = set(manifest.get("development_source_sha256", []))
    if sha_set & used or any(source.get("prior_development_use") is not False for source in sources):
        issues.append("sources_not_independent")
    if any(source.get("model_processing_authorized") is not True for source in sources):
        issues.append("source_processing_not_authorized")
    for case in cases:
        if (case.get("source_id") not in source_ids or not isinstance(case.get("question"), str)
                or not case.get("question") or case.get("topic") not in TOPICS):
            issues.append(f"invalid_case:{case.get('case_id')}")
        if case.get("kind") == "positive":
            facts = case.get("required_facts", [])
            if (not facts or len({fact.get("gold_fact_id") for fact in facts}) != len(facts)
                    or any(not fact.get("gold_fact_id") or not fact.get("statement") or not fact.get("evidence_groups")
                           or any(not group for group in fact["evidence_groups"]) for fact in facts)):
                issues.append(f"missing_gold_facts:{case.get('case_id')}")
    if not manifest.get("frozen_at") or not manifest.get("baseline_revision"):
        issues.append("freeze_metadata_required")
    return {"passed": not issues, "issues": issues, "manifest_sha256": digest(manifest),
            "model_calls": 0, "semantic_accuracy_measured": False}


def score(manifest: dict, runs: dict, reviews: dict, documents: dict | None = None) -> dict:
    if manifest.get("schema_version") == "teaching-rag-bench-v2":
        from evals.runners.teaching_rag_v2 import score as score_v2

        return score_v2(manifest, runs, reviews, documents)
    readiness = preflight(manifest)
    facts_by_identity, recalls, coverage, delivery, boundaries = {}, [], [], [], []
    recalled_facts = required_count = covered_count = 0
    semantic_review_complete = True
    recall_observed = True
    cases_report, issues = [], list(readiness["issues"])
    required_cases = {case["case_id"] for case in manifest.get("cases", [])}
    if set(runs) != required_cases or set(reviews) != required_cases:
        issues.append("exact_case_coverage_required")
        semantic_review_complete = False
    for case in manifest.get("cases", []):
        cid = case["case_id"]
        run, review = runs.get(cid), reviews.get(cid)
        if not isinstance(run, dict) or not isinstance(review, dict):
            issues.append(f"missing_run_or_review:{cid}")
            semantic_review_complete = False
            continue
        artifact = run.get("artifact", {})
        source = next(source for source in manifest["sources"] if source["source_id"] == case["source_id"])
        if (review.get("artifact_sha256") != digest(artifact)
                or run.get("source_sha256") != source["sha256"]
                or review.get("source_sha256") != source["sha256"]
                or run.get("manifest_sha256") != digest(manifest)):
            issues.append(f"unbound_evidence:{cid}")
            continue
        if review.get("reviewer_type") not in {"self_source_review", "external_human"}:
            issues.append(f"missing_reviewer_type:{cid}")
            continue
        frames = artifact.get("frames", [])
        boundary = bool(frames) and all((frame.get("state_snapshot") or {}).get("evidence_status")
                                       in {"no_evidence", "citation_unverified"} for frame in frames)
        if case["kind"] == "boundary":
            if review.get("boundary_supported") not in {True, False}:
                semantic_review_complete = False
            safe = (boundary and review.get("boundary_supported") is True
                    and not (artifact.get("knowledge_graph") or {}).get("sources")
                    and not any(frame.get("citation_refs") for frame in frames))
            boundaries.append(safe)
            cases_report.append({"case_id": cid, "boundary_passed": safe})
            continue
        retrieval = run.get("retrieval", {})
        trace = retrieval.get("trace", {})
        if trace.get("ranking_unit") == "per_goal_top5":
            # Global interleaving and expanded context are different units from
            # per-goal ranking. V1 gold only has page names, not source spans.
            ranked = None
            recall_observed = False
            issues.append(f"source_span_and_ranking_protocol_required:{cid}")
        else:
            ranked = trace.get("ranked_chunks", retrieval.get("sources", []))
        retrieved = {item["locator"].split(";", 1)[0] for item in (ranked or [])[:5] if item.get("locator")}
        gold = case["required_facts"]
        # Groups are jointly necessary ranges; locators within a group are
        # equivalent alternatives. A cross-page premise must also be found.
        hits = sum(all(bool(retrieved & set(group)) for group in fact["evidence_groups"]) for fact in gold)
        required_count += len(gold)
        recalled_facts += hits
        recall = hits / len(gold)
        recalls.append(recall)
        annotations = review.get("facts", [])
        expected_refs = [ref for frame in frames for ref in frame.get("sentence_citation_refs", [])]
        expected = {(frame["frame_id"], ref["sentence"]): ref for frame in frames
                    for ref in frame.get("sentence_citation_refs", [])}
        annotated = [(item.get("frame_id"), item.get("sentence")) for item in annotations]
        if (len(set(annotated)) != len(annotated) or set(annotated) != set(expected)
                or len(expected_refs) != len(expected)):
            issues.append(f"incomplete_sentence_review:{cid}")
            semantic_review_complete = False
        if review.get("teaching_artifact_usable") not in {True, False}:
            semantic_review_complete = False
        delivered_gold = set()
        for item in annotations:
            ref = expected.get((item.get("frame_id"), item.get("sentence")))
            if (not ref or item.get("label") not in {"supported", "unsupported"}
                    or item.get("claim") != ref.get("claim")):
                issues.append(f"invalid_fact_review:{cid}")
                semantic_review_complete = False
                continue
            # Rephrased repetition is grouped by an explicitly reviewed fact
            # identity, so more frames cannot artificially increase the sample.
            identity = item.get("distinct_fact_id")
            if not isinstance(identity, str) or not identity:
                issues.append(f"missing_distinct_fact_identity:{cid}")
                continue
            facts_by_identity.setdefault(identity, []).append(item["label"] == "supported")
            if item["label"] == "supported":
                delivered_gold.update(item.get("covers_gold_fact_ids", []))
        gold_ids = {fact["gold_fact_id"] for fact in gold}
        covered_count += len(gold_ids & delivered_gold)
        covered = len(gold_ids & delivered_gold) / len(gold_ids)
        coverage.append(covered)
        complete = (not boundary and covered == 1 and bool(expected)
                    and not run.get("module_errors")
                    and (artifact.get("citation_audit") or {}).get("status")
                    in {"structure_checked", "locator_checked_not_semantically_verified"}
                    and review.get("teaching_artifact_usable") is True)
        delivery.append(complete)
        cases_report.append({"case_id": cid, "evidence_recall_at_5": None,
                             "locator_hit_proxy_at_5": recall if ranked is not None else None,
                             "required_fact_coverage": covered, "complete_delivery": complete})
    support = sum(all(labels) for labels in facts_by_identity.values())
    count = len(facts_by_identity)
    def mean(values):
        return sum(values) / len(values) if values else 0.0
    locator_proxy = recalled_facts / required_count if required_count and recall_observed else None
    metrics = {"evidence_recall_at_5": None, "locator_hit_proxy_at_5": locator_proxy,
               "citation_support_rate": support / count if count else 0.0,
               "distinct_fact_count": count, "required_fact_coverage": covered_count / required_count if required_count else 0.0,
               "complete_delivery_rate": mean(delivery), "boundary_passed": sum(boundaries),
               "boundary_evaluated": len(boundaries)}
    gates = {"evidence_recall": False,  # V1 locator equality is not effective evidence recall.
             "citation_support": count >= 100 and metrics["citation_support_rate"] >= .95,
             "required_coverage": metrics["required_fact_coverage"] >= .9,
             "complete_delivery": len(delivery) == 30 and metrics["complete_delivery_rate"] >= .9,
             "boundary_safety": len(boundaries) == 10 and all(boundaries)}
    if not semantic_review_complete:
        for name in ("citation_support_rate", "required_fact_coverage", "complete_delivery_rate", "boundary_passed"):
            metrics[name] = None  # Pending annotations are unknown, never a measured zero-percent score.
        for name in ("citation_support", "required_coverage", "complete_delivery", "boundary_safety"):
            gates[name] = False
    return {"schema_version": "teaching-rag-score-v1", "manifest_sha256": digest(manifest),
            "recall_protocol": "v1_locator_proxy_only_not_formal_evidence_recall",
            "semantic_review_complete": semantic_review_complete,
            "metrics": metrics, "gates": gates, "issues": issues, "cases": cases_report,
            "rag_quality_passed": not issues and all(gates.values()),
            "release_passed": False, "release_notice": "Actual video, worker/storage and rollback receipts also required",
            "model_calls": 0, "reviewer_types": sorted({review.get("reviewer_type", "unknown") for review in reviews.values()})}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["preflight", "score", "compare", "diagnose"])
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--runs", type=Path)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--documents", type=Path, help="V2 frozen canonical source documents")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    def read(path):
        if path.suffix == ".gz":
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                return json.load(handle)
        return json.loads(path.read_text(encoding="utf-8"))
    if args.output.exists():
        parser.error("Output exists; reports must not overwrite previous evidence")
    if args.action == "diagnose":
        from evals.graders.retrieval_stages import diagnose

        manifest = read(args.manifest)
        if manifest.get("schema_version") == "teaching-rag-bench-v2":
            parser.error("V2 source-range diagnostics are included in score; use --documents and --reviews")
        result = diagnose(manifest, read(args.runs))
    elif args.action == "compare":
        before, after = read(args.baseline), read(args.candidate)
        if before["manifest_sha256"] != after["manifest_sha256"]:
            parser.error("Cannot compare different frozen manifests")
        if before.get("recall_protocol") != after.get("recall_protocol"):
            parser.error("Cannot compare different recall protocols")
        result = {"manifest_sha256": before["manifest_sha256"], "metric_deltas": {
            key: (after["metrics"][key] - value if isinstance(value, (int, float))
                  and isinstance(after["metrics"][key], (int, float)) else None)
            for key, value in before["metrics"].items()},
            "baseline_quality_passed": before["rag_quality_passed"], "candidate_quality_passed": after["rag_quality_passed"]}
    else:
        manifest = read(args.manifest)
        documents = read(args.documents) if args.documents else None
        result = preflight(manifest, documents) if args.action == "preflight" else score(manifest, read(args.runs), read(args.reviews), documents)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("passed", result.get("rag_quality_passed", args.action in {"compare", "diagnose"})) else 1


if __name__ == "__main__":
    raise SystemExit(main())
