"""Prepare exact-span draft annotations, never claim independent readiness."""

import argparse
import hashlib
import json
from pathlib import Path

from evals.datasets.evidence_module_candidates_20261110.bfs_annotations import CASES, SOURCE_ID


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("New output required; never overwrite annotations")
    sources = json.loads((args.source_dir / "candidate-source-preparation.json").read_text(encoding="utf-8"))["sources"]
    source = next(s for s in sources if s["source_id"] == SOURCE_ID)
    raw = (args.source_dir / source["path"]).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == source["sha256"]
    document = json.loads((args.source_dir / source["canonical_path"]).read_text(encoding="utf-8"))
    text = document["sections"]["section:1"]
    cases = []
    for i, (question, rows) in enumerate(CASES, 1):
        facts = []
        for statement, quote in rows:
            start = text.index(quote)
            facts.append({"gold_fact_id": "ev_" + hashlib.sha256((SOURCE_ID + statement).encode()).hexdigest()[:24],
                          "statement": statement, "evidence_groups": [[{"source_id": SOURCE_ID, "locator": "section:1",
                              "start": start, "end": start + len(quote), "quote": quote}]]})
        cases.append({"case_id": f"ev_bfs_{i:02}", "kind": "positive", "topic": "bfs",
                      "question": "仅依据 Julia bfs.jl 文件，" + question,
                      "source_ids": [s["source_id"] for s in sources], "required_facts": facts, "constraints": {}})
    result = {"status": "partial_draft_not_frozen", "independence_verified": False, "provider_calls": 0,
              "cases": cases, "positive_cases": len(cases),
              "distinct_gold_facts": len({f["gold_fact_id"] for c in cases for f in c["required_facts"]}),
              "missing": ["historical exposure audit", "bubble sort and Dijkstra cases", "10 boundary cases", "final source review and freeze"]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps({k: result[k] for k in ("status", "positive_cases", "distinct_gold_facts", "provider_calls")}))


if __name__ == "__main__":
    main()
