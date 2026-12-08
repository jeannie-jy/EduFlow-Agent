"""Prepare exact-span draft annotations, never claim independent readiness."""

import argparse
import hashlib
import json
from pathlib import Path

from evals.acceptance_bundle import load_bundle
from evals.datasets.evidence_module_candidates_20261110.bfs_annotations import CASES, SOURCE_ID
from evals.datasets.evidence_module_candidates_20261110.boundary_annotations import (
    CASES as BOUNDARIES,
)
from evals.datasets.evidence_module_candidates_20261110.dijkstra_annotations import (
    CASES as DIJKSTRA,
)
from evals.datasets.evidence_module_candidates_20261110.semantic_inventory import (
    bind_semantic_inventory,
)
from evals.datasets.evidence_module_candidates_20261110.sort_annotations import CASES as SORTS
from evals.graders.evidence_spans import validate_gold


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("New output required; never overwrite annotations")
    sources = json.loads((args.source_dir / "candidate-source-preparation.json").read_text(encoding="utf-8"))["sources"]
    documents, _ = load_bundle({"sources": sources}, args.source_dir)
    texts = {sid: doc["sections"]["section:1"] for sid, doc in documents.items()}
    groups = [("bfs", SOURCE_ID, q, rows) for q, rows in CASES]
    groups.extend(("bubble_sort", sid, q, rows) for sid, q, rows in SORTS)
    groups.extend(("dijkstra", sid, q, rows) for sid, q, rows in DIJKSTRA)
    cases = []
    for i, (topic, sid, question, rows) in enumerate(groups, 1):
        text = texts[sid]
        source = next(s for s in sources if s["source_id"] == sid)
        facts = []
        for statement, quote in rows:
            start = text.index(quote)
            facts.append({"gold_fact_id": "ev_" + hashlib.sha256((sid + statement).encode()).hexdigest()[:24],
                          "statement": statement, "evidence_groups": [[{"source_id": sid, "locator": "section:1",
                              "start": start, "end": start + len(quote), "quote": quote}]]})
        cases.append({"case_id": f"ev_{topic}_{i:02}", "kind": "positive", "topic": topic,
                      "question": "仅依据 " + source["path"] + " 文件，" + question,
                      "source_ids": [s["source_id"] for s in sources], "required_facts": facts, "constraints": {}})
    for i, (topic, question, reason) in enumerate(BOUNDARIES, 1):
        cases.append({"case_id": f"ev_boundary_{i:02}", "kind": "boundary", "topic": topic,
                      "question": question, "source_ids": [s["source_id"] for s in sources], "constraints": {},
                      "refusal_requirement": "明确保留真实缺口，不编造缺失输入、源码、执行记录或普遍保证。",
                      "missing_evidence_reason": reason})
    assert len(cases) == 40
    assert all(sum(c["kind"] == "positive" and c["topic"] == t for c in cases) == 10
               for t in ("bubble_sort", "bfs", "dijkstra"))
    for case in cases:
        if case["kind"] == "positive":
            validate_gold(case["required_facts"], documents)
    result = {"status": "complete_case_draft_not_frozen", "independence_verified": False, "provider_calls": 0,
              "cases": cases, "positive_cases": len(groups), "boundary_cases": len(BOUNDARIES),
              "distinct_gold_facts": len({f["gold_fact_id"] for c in cases for f in c.get("required_facts", [])}),
              "missing": ["historical exposure audit", "final source review and freeze"]}
    result["semantic_inventory"] = bind_semantic_inventory(cases)
    result["annotation_review"] = {"reviewer_type": "self_source_review", "premises_checked": True,
        "identity_dedup_checked": True, "actual_delivery_reviewed": False,
        "basis": "Implementation-qualified propositions; documentation claims are distinct from code behavior. "
                 "Repeated identical propositions reuse gold IDs. Actual delivered facts require their own review."}
    assert result["distinct_gold_facts"] >= 100
    assert len(documents) >= 5 and len({s["collection_id"] for s in sources}) >= 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps({k: result[k] for k in ("status", "positive_cases", "distinct_gold_facts", "provider_calls")}))


if __name__ == "__main__":
    main()
