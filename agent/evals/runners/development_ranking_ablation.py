"""Replay RRF versus saved local reranking on the same observed candidate pools.

This isolates ranking within a revealed development corpus. It cannot measure
vector-only retrieval, parsing effects, generated answers or independent quality.
"""

from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

from evals.graders.evidence_spans import PROTOCOL, diagnose, measure
from services.teaching_evidence import digest


def round_robin(rankings: list[list[dict]]) -> list[dict]:
    rows, seen = [], set()
    for index in range(max((len(group) for group in rankings), default=0)):
        for group in rankings:
            if index >= len(group):
                continue
            row = group[index]
            key = (row.get("source_key"), row.get("version"), row.get("chunk_id"))
            if key not in seen:
                rows.append(row)
                seen.add(key)
    return rows


def identity(row: dict) -> tuple:
    return row["source_key"], row["version"], row["chunk_id"]


def replay(bundle: dict) -> dict:
    cases = []
    for case in bundle["cases"]:
        trace = case["retrieval"]["trace"]
        if trace.get("case_ranking_protocol") != PROTOCOL:
            raise ValueError("observed_round_robin_protocol_required")
        groups = trace["goal_traces"]
        # The candidate list is the recorded pre-rerank RRF union, not an
        # inferred vector/lexical channel ranking.
        before = round_robin([group["candidate_chunks"] for group in groups])
        after = round_robin([group["ranked_chunks"] for group in groups])
        if [identity(row) for row in after] != [identity(row) for row in trace["case_ranked_chunks"]]:
            raise ValueError("saved_case_ranking_changed")
        for group in groups:
            candidates, ranked = group["candidate_chunks"], group["ranked_chunks"]
            if group.get("reranker", {}).get("status") != "ok":
                raise ValueError("successful_local_reranking_required")
            scores = [row["rrf_score"] for row in candidates]
            if scores != sorted(scores, reverse=True):
                raise ValueError("saved_rrf_order_required")
            if (len({identity(row) for row in candidates}) != len(candidates)
                    or len({identity(row) for row in ranked}) != len(ranked)
                    or {identity(row) for row in candidates} != {identity(row) for row in ranked}):
                raise ValueError("reranking_candidate_pool_changed")
            envelopes = {identity(row): (row["locator"], row["content"]) for row in candidates}
            if any(envelopes[identity(row)] != (row["locator"], row["content"]) for row in ranked):
                raise ValueError("reranking_candidate_content_changed")
        args = (case["bindings"], case["documents"])
        cases.append({"case_id": case["case_id"], "input_sha256": digest(case),
            "rrf_top5_same_pool": measure(case["facts"], before[:5], *args),
            "local_top5_same_pool": measure(case["facts"], after[:5], *args),
            "observed_context_stages": diagnose(case["facts"], case["retrieval"], *args)})
    totals = {}
    for stage in ("rrf_top5_same_pool", "local_top5_same_pool"):
        results = [case[stage] for case in cases]
        hits = sum(result["hits"] for result in results) if all(result["hits"] is not None for result in results) else None
        required = sum(result["required"] for result in results)
        totals[stage] = {"hits": hits, "required": required,
                         "recall": hits / required if hits is not None and required else None}
    return {"protocol": "revealed_development_same_pool_ranking_v1", "input_sha256": digest(bundle),
        "cases": cases, "totals": totals, "model_calls": 0, "independent_acceptance": False,
        "formal_acceptance_passed": False, "full_pipeline_ablation_complete": False,
        "limits": "Saved candidate pools and queries only; gold annotated after diagnosis. Context/repair stages are observed diagnostics, not causal ablations."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    opener = gzip.open if args.input.suffix == ".gz" else open
    with opener(args.input, "rt", encoding="utf-8") as handle:
        result = replay(json.load(handle))
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(json.dumps(result["totals"], indent=2))


if __name__ == "__main__":
    main()
