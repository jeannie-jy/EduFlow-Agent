"""Offline query-input experiment on revealed, unchanged candidate pools."""

from __future__ import annotations

import argparse
import copy
import gzip
import json
from pathlib import Path

from evals.runners.development_ranking_ablation import replay, round_robin
from services.local_reranker import LocalReranker
from services.teaching_evidence import digest


def rank_bundle(bundle: dict, backend: LocalReranker) -> tuple[dict, dict]:
    original_hash = digest(bundle)
    bundle = copy.deepcopy(bundle)
    calls = 0
    for case in bundle["cases"]:
        retrieval = case["retrieval"]
        goals = {goal["goal_id"]: goal for goal in retrieval["query_plan"]["goals"]}
        groups = retrieval["trace"]["goal_traces"]
        for group in groups:
            goal = goals[group["goal_id"]]
            queries = "\n".join(goal["queries"])
            detailed = goal["description"] + "\n" + queries
            query = detailed if len(detailed) <= 1000 else queries
            ranked, trace = backend.rank(query, group["candidate_chunks"])
            group["ranked_chunks"] = ranked
            group["reranker"] = {**trace, "status": "ok", "query": query,
                                 "query_protocol": "goal_description_and_full_queries_v1"}
            calls += 1
            print(case["case_id"], group["goal_id"], trace["elapsed_ms"], flush=True)
        retrieval["trace"]["case_ranked_chunks"] = round_robin([g["ranked_chunks"] for g in groups])
        # Context selection, expansion, repair and generation were not rerun.
        for key in ("expanded_context", "initial_expanded_context"):
            retrieval["trace"].pop(key, None)
        retrieval.pop("fact_revision", None)
        retrieval.pop("sources", None)
    result = replay(bundle)
    result["experiment"] = {"original_input_sha256": original_hash,
                            "query_protocol": "goal_description_and_full_queries_v1",
                            "provider_calls": 0, "reranker_calls": calls}
    return bundle, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output-input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    args = parser.parse_args()
    if args.output.exists() or args.output_input.exists() or args.output_input == args.output:
        parser.error("distinct new output paths required")
    with gzip.open(args.input, "rt", encoding="utf-8") as handle:
        bundle = json.load(handle)
    bundle, result = rank_bundle(bundle, LocalReranker(args.model_dir, args.device))
    with gzip.open(args.output_input, "xt", encoding="utf-8") as handle:
        json.dump(bundle, handle, ensure_ascii=False, indent=2)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(json.dumps(result["totals"], indent=2))


if __name__ == "__main__":
    main()
