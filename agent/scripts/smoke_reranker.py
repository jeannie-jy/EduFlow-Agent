"""Synthetic local runtime checks, explicitly not RAG quality acceptance."""

import argparse
import json
from pathlib import Path

from config import get_settings
from services.local_reranker import LocalReranker


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    output = args.output.resolve()
    if output.exists() or not output.is_relative_to(root):
        parser.error("New output file inside the repository required")
    output.parent.mkdir(parents=True, exist_ok=True)
    backend = LocalReranker(get_settings().reranker_model_dir, args.device)
    cases = [
        ("冒泡排序如何进行相邻比较与交换？", "Bubble sort compares adjacent elements and swaps them if they are out of order."),
        ("BFS 为什么使用 FIFO 队列？", "Breadth-first search uses a first-in first-out queue to process vertices in the order they were discovered."),
        ("Dijkstra 的边权前提是什么？", "Dijkstra's shortest path algorithm requires all edge weights to be non-negative."),
    ]
    receipt = {"schema_version": "local-reranker-smoke-v1", "synthetic_only": True,
               "quality_acceptance": False, "provider_model_calls": 0, "runs": []}
    try:
        for index, (query, relevant) in enumerate(cases):
            tail = "这段内容介绍课堂管理。" * 80 + relevant if index == 2 and args.device != "cpu" else relevant
            rows = [{"chunk_id": "positive", "content": tail, "rrf_score": 0.01},
                    {"chunk_id": "distractor", "content": "Teachers prepare class schedules and arrange classroom seating.", "rrf_score": 0.03}]
            ranked, trace = backend.rank(query, rows)
            passed = ranked[0]["chunk_id"] == "positive"
            if index == 2 and args.device != "cpu":
                passed = passed and ranked[0]["rerank_window"]["start"] > 0 and trace["window_count"] > 2
            receipt["runs"].append({"query": query, "ranked": ranked, "trace": trace, "passed": passed})
        receipt["passed"] = all(run["passed"] for run in receipt["runs"])
    except Exception as error:
        receipt.update({"passed": False, "error_type": type(error).__name__})
        raise
    finally:
        output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"passed": receipt["passed"], "output": str(output),
                      "devices": [run["trace"]["device"] for run in receipt["runs"]]}, ensure_ascii=False))
    return 0 if receipt["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
